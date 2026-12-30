"""Black Star: system health watchdog.

Runs as its own container next to the NVR (``python3 -m frigate.blackstar_watchdog``),
so it can still warn when the NVR process itself has stopped. Every minute it reads the
NVR's internal stats API and the storage folders, and pushes a phone alert through the
site's ntfy server when something stays wrong for longer than a grace period:

- the NVR does not answer;
- an enabled camera sends no video;
- a camera that records 24/7 has written no recording for several minutes;
- the recordings disk or the config disk is nearly full;
- the GPU is no longer visible;
- face recognition does not work, although the cameras do.

It sends one alert when a problem starts and one when it clears, plus an optional daily
"all OK" report that proves the alert path itself works. Settings come from environment
variables (see ``Settings.from_env``).
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import shutil
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import requests

from frigate.data_processing.common.face.ntfy import encode_header

logger = logging.getLogger("blackstar.watchdog")

RECORDINGS_DIR = "/media/frigate/recordings"
BACKUP_MARKER = "/config/.last-backup"  # written by deploy/backup.sh
UNKNOWN_WITHOUT_NVR = ("camera:", "recording:", "gpu", "face")
CONFIG_DIR = "/config"

# Health of face recognition as reported by the NVR -> what is wrong, what to do
FACE_PROBLEMS = {
    "stopped": (
        "The recognition service does not answer.",
        "Restart the NVR and check its log.",
    ),
    "starting": (
        "The recognition service has not finished starting.",
        "Check the NVR log.",
    ),
    "no_model": (
        "A face model file is missing or could not be loaded.",
        "Check config/model_cache, the internet connection and the NVR log.",
    ),
    "loading": (
        "The Face Library is not loaded.",
        "Check the free GPU memory (nvidia-smi) and the NVR log.",
    ),
    "failing": (
        "The face model gives errors.",
        "Check the graphics card (nvidia-smi), then restart the NVR.",
    ),
}


@dataclass(frozen=True)
class Issue:
    """A problem found by one check. ``key`` identifies it across checks."""

    key: str
    title: str
    message: str
    priority: int = 4  # ntfy: 5 urgent, 4 high, 3 default


@dataclass
class Settings:
    nvr_url: str = "http://blackstar-nvr:5000"
    ntfy_url: str = "http://ntfy/security-alerts"
    ntfy_token: str | None = None
    site_name: str = "Black Star NVR"
    interval: int = 60  # seconds between checks
    grace: int = 180  # seconds a problem must last before an alert
    recording_stall: int = 300  # seconds without a new 24/7 recording segment
    disk_warn: float = 90.0  # percent used
    disk_critical: float = 97.0
    daily_report: str | None = "08:00"  # local time, or None for no report
    backup_max_age: float = 36.0  # hours since the last backup before a warning

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)

        def num(name: str, default: float) -> float:
            value = env.get(name, "").strip()
            return float(value) if value else default

        token = env.get("FRIGATE_NTFY_TOKEN", "").strip()
        report = env.get("BLACKSTAR_WATCHDOG_DAILY_REPORT", "08:00").strip()
        return cls(
            nvr_url=env.get("BLACKSTAR_WATCHDOG_NVR_URL", cls.nvr_url).rstrip("/"),
            ntfy_url=env.get("BLACKSTAR_WATCHDOG_NTFY_URL", cls.ntfy_url),
            ntfy_token=token if token and token != "change-me" else None,
            site_name=env.get("BLACKSTAR_SITE_NAME", cls.site_name).strip()
            or cls.site_name,
            interval=int(num("BLACKSTAR_WATCHDOG_INTERVAL", cls.interval)),
            grace=int(num("BLACKSTAR_WATCHDOG_GRACE", cls.grace)),
            recording_stall=int(
                num("BLACKSTAR_WATCHDOG_RECORDING_STALL", cls.recording_stall)
            ),
            disk_warn=num("BLACKSTAR_WATCHDOG_DISK_WARN", cls.disk_warn),
            disk_critical=num("BLACKSTAR_WATCHDOG_DISK_CRITICAL", cls.disk_critical),
            daily_report=None if report.lower() in ("", "off", "none") else report,
            backup_max_age=num("BLACKSTAR_WATCHDOG_BACKUP_MAX_AGE", cls.backup_max_age),
        )


# ---------------------------------------------------------------- checks


def records_continuously(camera: dict[str, Any]) -> bool:
    """True if the camera is set to record 24/7, so a new segment is always expected."""
    record = camera.get("record") or {}
    if not record.get("enabled"):
        return False
    continuous = (record.get("continuous") or {}).get("days")
    if continuous is None:  # older config layout
        continuous = (record.get("retain") or {}).get("days", 0)
    return float(continuous or 0) > 0


def newest_segment_age(
    camera: str, now: float, recordings_dir: str = RECORDINGS_DIR
) -> float | None:
    """Seconds since the camera's newest recording segment, looking at the last two hours.

    Recordings are stored as ``<dir>/YYYY-MM-DD/HH/<camera>/MM.SS.mp4`` in UTC.
    Returns None when no segment was found in that window.
    """
    newest = None
    for hours_back in (0, 1):
        t = dt.datetime.fromtimestamp(now, dt.UTC) - dt.timedelta(hours=hours_back)
        folder = os.path.join(
            recordings_dir, t.strftime("%Y-%m-%d"), t.strftime("%H"), camera
        )
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_file():
                        mtime = entry.stat().st_mtime
                        newest = mtime if newest is None else max(newest, mtime)
        except FileNotFoundError:
            continue
        if newest is not None:
            break
    return None if newest is None else max(0.0, now - newest)


def last_backup_age(now: float, marker: str = BACKUP_MARKER) -> float | None:
    """Seconds since backup.sh last succeeded, or None if it has never run here."""
    try:
        with open(marker, encoding="utf-8") as f:
            return max(0.0, now - float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return None


def disk_usage_percent(path: str) -> float | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return 100.0 * usage.used / usage.total if usage.total else None


def face_state(stats: dict[str, Any]) -> str | None:
    """Health of face recognition, or None if it is switched off or not reported."""
    return (stats.get("face_recognition") or {}).get("state")


def check_system(
    stats: dict[str, Any] | None,
    config: dict[str, Any] | None,
    settings: Settings,
    now: float,
    segment_age: Callable[[str, float], float | None] = newest_segment_age,
    disk_percent: Callable[[str], float | None] = disk_usage_percent,
    backup_age: Callable[[float], float | None] = last_backup_age,
) -> list[Issue]:
    """Every problem visible right now. ``stats``/``config`` are None if the NVR is down."""
    issues: list[Issue] = []

    if stats is None or config is None:
        issues.append(
            Issue(
                "nvr",
                "NVR not responding",
                "The NVR service does not answer: live view, recording and alerts may be "
                "stopped. Check the server (docker compose ps).",
                priority=5,
            )
        )
    else:
        cameras_config = config.get("cameras") or {}
        cameras_stats = stats.get("cameras") or {}
        for name, cam in cameras_config.items():
            if not cam.get("enabled", True):
                continue
            label = (cam.get("friendly_name") or name).strip() or name
            fps = (cameras_stats.get(name) or {}).get("camera_fps", 0) or 0
            if fps <= 0:
                issues.append(
                    Issue(
                        f"camera:{name}",
                        f"Camera offline: {label}",
                        f"{label} sends no video. Check its power, network cable and "
                        "password.",
                    )
                )
                continue  # a recording gap is expected while it is offline
            if records_continuously(cam):
                age = segment_age(name, now)
                if age is None or age > settings.recording_stall:
                    minutes = "over an hour" if age is None else f"{int(age // 60)} min"
                    issues.append(
                        Issue(
                            f"recording:{name}",
                            f"Recording stopped: {label}",
                            f"No new recording from {label} for {minutes}, although the "
                            "camera is online. Check the recordings disk and the NVR log.",
                            priority=5,
                        )
                    )

        gpus = stats.get("gpu_usages") or {}
        if any(isinstance(g, dict) and g.get("gpu") == "" for g in gpus.values()):
            issues.append(
                Issue(
                    "gpu",
                    "GPU not available",
                    "The NVR cannot read the graphics card. Video decoding and face "
                    "recognition may be slow or stopped. Check the NVIDIA driver "
                    "(nvidia-smi) and restart the NVR.",
                )
            )

        state = face_state(stats)
        if state is not None and state not in ("ok", "empty"):
            reason, action = FACE_PROBLEMS.get(state, (f"State: {state}.", ""))
            issues.append(
                Issue(
                    "face",
                    "Face recognition not working",
                    f"{reason} Nobody is recognized and there are no alerts about "
                    f"unauthorized persons. {action}".strip(),
                    priority=5,
                )
            )

    for key, label, path in (
        ("disk:recordings", "Recordings disk", RECORDINGS_DIR),
        ("disk:config", "System disk (config/)", CONFIG_DIR),
    ):
        percent = disk_percent(path)
        if percent is None or percent < settings.disk_warn:
            continue
        critical = percent >= settings.disk_critical
        issues.append(
            Issue(
                key,
                f"{label} {'full' if critical else 'nearly full'}: {percent:.0f}%",
                f"{label} is {percent:.0f}% full."
                + (
                    " The oldest recordings are deleted automatically to make room."
                    if key == "disk:recordings"
                    else " Free space or the database and Face Library may stop saving."
                ),
                priority=5 if critical else 4,
            )
        )

    # Only once backups are set up (backup.sh has run at least once).
    age = backup_age(now)
    if age is not None and age > settings.backup_max_age * 3600:
        issues.append(
            Issue(
                "backup",
                "Backup overdue",
                f"The last successful backup was {age / 3600:.0f} hours ago. Check the "
                "backup disk and: journalctl -u blackstar-backup",
            )
        )

    return issues


# ---------------------------------------------------------------- alert state


@dataclass
class Message:
    title: str
    message: str
    priority: int
    tags: str


@dataclass
class AlertState:
    """Turns repeated checks into one alert per problem and one 'resolved' per fix."""

    grace: int
    first_seen: dict[str, float] = field(default_factory=dict)
    alerted: dict[str, Issue] = field(default_factory=dict)

    def update(
        self, issues: list[Issue], now: float, unknown: tuple[str, ...] = ()
    ) -> list[Message]:
        """``unknown``: key prefixes that could not be checked this time (e.g. cameras
        while the NVR is down). Their state is kept as it was: no alert, no 'resolved'."""
        messages: list[Message] = []
        current = {issue.key: issue for issue in issues}

        for key, issue in current.items():
            self.first_seen.setdefault(key, now)
            if key not in self.alerted and now - self.first_seen[key] >= self.grace:
                self.alerted[key] = issue
                messages.append(
                    Message(issue.title, issue.message, issue.priority, "warning")
                )

        for key in list(self.first_seen):
            if key in current or (unknown and key.startswith(unknown)):
                continue
            self.first_seen.pop(key)
            resolved = self.alerted.pop(key, None)
            if resolved is not None:
                messages.append(
                    Message(
                        f"Resolved: {resolved.title}",
                        "Back to normal.",
                        3,
                        "white_check_mark",
                    )
                )
        return messages

    def open_problems(self) -> list[Issue]:
        return list(self.alerted.values())


def daily_report_text(
    stats: dict[str, Any] | None,
    config: dict[str, Any] | None,
    problems: list[Issue],
    disk_percent: Callable[[str], float | None] = disk_usage_percent,
    backup_age: Callable[[float], float | None] = last_backup_age,
    now: float | None = None,
) -> Message:
    if stats is None or config is None:
        return Message(
            "Daily check: NVR not responding",
            "The NVR service does not answer. Check the server.",
            4,
            "warning",
        )
    enabled = [
        n for n, c in (config.get("cameras") or {}).items() if c.get("enabled", True)
    ]
    online = [
        n
        for n in enabled
        if ((stats.get("cameras") or {}).get(n) or {}).get("camera_fps", 0) > 0
    ]
    disk = disk_percent(RECORDINGS_DIR)
    parts = [f"Cameras online: {len(online)} of {len(enabled)}."]
    if disk is not None:
        parts.append(f"Recordings disk {disk:.0f}% full.")
    face = face_state(stats)
    if face == "ok":
        parts.append("Face recognition works.")
    elif face == "empty":
        parts.append(
            "Nobody is enrolled in the Face Library, so there are no alerts about "
            "unauthorized persons."
        )
    elif face is not None:
        parts.append("Face recognition does not work.")
    age = backup_age(time.time() if now is None else now)
    parts.append(
        "Backups: not set up."
        if age is None
        else f"Last backup {age / 3600:.0f} h ago."
    )
    if problems:
        parts.append("Open problems: " + "; ".join(p.title for p in problems) + ".")
        return Message("Daily check: attention needed", " ".join(parts), 3, "warning")
    parts.append("Alerts are working.")
    return Message("Daily check: all OK", " ".join(parts), 2, "white_check_mark")


# ---------------------------------------------------------------- I/O


def fetch_json(url: str, timeout: float = 10) -> dict[str, Any] | None:
    try:
        response = requests.get(url, timeout=timeout)
        if response.ok:
            return response.json()
        logger.warning(f"{url}: HTTP {response.status_code}")
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"{url}: {e}")
    return None


def send(settings: Settings, msg: Message) -> bool:
    headers = {
        "Title": encode_header(f"{settings.site_name}: {msg.title}"),
        "Priority": str(msg.priority),
        "Tags": msg.tags,
    }
    if settings.ntfy_token:
        headers["Authorization"] = f"Bearer {settings.ntfy_token}"
    try:
        response = requests.post(
            settings.ntfy_url,
            data=msg.message.encode("utf-8"),
            headers=headers,
            timeout=15,
        )
        if response.ok:
            return True
        logger.warning(f"ntfy: HTTP {response.status_code}")
    except requests.RequestException as e:
        logger.warning(f"ntfy: {e}")
    return False


def run(settings: Settings) -> None:
    state = AlertState(grace=settings.grace)
    last_report_day: dt.date | None = dt.date.today()  # first report tomorrow
    stopping = False

    def stop(*_: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    logger.info(
        f"Watching {settings.nvr_url} every {settings.interval}s, alerts to "
        f"{settings.ntfy_url} ({'with' if settings.ntfy_token else 'without'} token)"
    )
    while not stopping:
        now = time.time()
        stats = fetch_json(f"{settings.nvr_url}/api/stats")
        config = fetch_json(f"{settings.nvr_url}/api/config") if stats else None
        issues = check_system(stats, config, settings, now)

        # Without stats, camera, recording and GPU states are unknown, not fixed.
        unknown = UNKNOWN_WITHOUT_NVR if stats is None or config is None else ()
        for msg in state.update(issues, now, unknown):
            logger.warning(f"{msg.title}: {msg.message}")
            send(settings, msg)

        if settings.daily_report:
            local = dt.datetime.now()
            if (
                local.date() != last_report_day
                and local.strftime("%H:%M") >= settings.daily_report
            ):
                last_report_day = local.date()
                send(settings, daily_report_text(stats, config, state.open_problems()))

        for _ in range(settings.interval):
            if stopping:
                break
            time.sleep(1)
    logger.info("Watchdog stopped")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    run(Settings.from_env())
