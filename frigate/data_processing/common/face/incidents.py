"""Black Star: on-disk record of unauthorized-person incidents.

Layout under ``/media/frigate/clips/unauthorized``::

    <incident_id>/incident.json   metadata and sighting timeline
    <incident_id>/handling.json   who dealt with it, notes, whether to keep it
    <incident_id>/face.webp       face crop that raised the first alert
    <incident_id>/<ts>-<camera>.jpg  tracking photos (one per interval)

The face processor writes ``incident.json`` and the images. The API writes
``handling.json``: the two run in separate processes, so each file has one
writer. Images are served by the web server under ``/clips/unauthorized/...``.
"""

import json
import logging
import os
import shutil
import threading
import time
from typing import Any

from frigate.const import CLIPS_DIR

logger = logging.getLogger(__name__)

INCIDENTS_DIR = os.path.join(CLIPS_DIR, "unauthorized")
INCIDENT_FILE = "incident.json"
HANDLING_FILE = "handling.json"
MAX_SIGHTINGS = 2000
MAX_LOG = 500

STATUS_NEW = "new"
STATUS_IN_PROGRESS = "in_progress"
STATUS_HANDLED = "handled"

# a person is usually still in view while a guard closes the incident
SEEN_AGAIN_AFTER = 5 * 60


class IncidentLogFull(Exception):
    """The incident has ``MAX_LOG`` entries; old ones are never dropped."""


def _safe_id(incident_id: str) -> bool:
    return bool(incident_id) and all(c.isalnum() or c in "-_" for c in incident_id)


def _empty_handling() -> dict[str, Any]:
    return {
        "status": STATUS_NEW,
        "outcome": None,
        "user": None,  # who set the status, and when
        "updated": None,
        "keep": False,
        "log": [],  # every change and note, oldest first
    }


def is_open(incident: dict[str, Any]) -> bool:
    """True while someone still has to look at an incident from ``get`` or ``list``."""
    handling = incident["handling"]
    return handling["status"] != STATUS_HANDLED or handling["seen_again"]


def limit_to_cameras(
    incident: dict[str, Any], cameras: set[str]
) -> dict[str, Any] | None:
    """The part of an incident seen on ``cameras``; None if there is none."""
    if not cameras.intersection(incident["cameras"]):
        return None

    sightings = [s for s in incident["sightings"] if s["camera"] in cameras]
    faces = {f: c for f, c in incident.get("faces", {}).items() if c in cameras}
    # incidents from before "event_cameras" only know the camera of a sighting
    events = {s["event_id"] for s in sightings}
    events.update(
        e for e, c in incident.get("event_cameras", {}).items() if c in cameras
    )
    face = incident.get("face")
    return {
        **incident,
        "cameras": [c for c in incident["cameras"] if c in cameras],
        "sightings": sightings,
        "faces": faces,
        "event_cameras": {
            e: c for e, c in incident.get("event_cameras", {}).items() if c in cameras
        },
        "events": [e for e in incident["events"] if e in events],
        "face": face if face in faces else next(iter(faces), None),
    }


class IncidentStore:
    def __init__(self, base_dir: str = INCIDENTS_DIR) -> None:
        self.base_dir = base_dir
        self._lock = threading.Lock()

    def _dir(self, incident_id: str) -> str:
        if not _safe_id(incident_id):
            raise ValueError(f"invalid incident id {incident_id!r}")
        return os.path.join(self.base_dir, incident_id)

    def _read(self, incident_id: str) -> dict[str, Any] | None:
        folder = self._dir(incident_id)
        try:
            with open(os.path.join(folder, INCIDENT_FILE), encoding="utf-8") as f:
                incident: dict[str, Any] = json.load(f)
        except (OSError, ValueError):
            return None

        # fall back to any saved face crop if the recorded one is missing
        face = incident.get("face")
        if not face or not os.path.exists(os.path.join(folder, face)):
            crops = sorted(f for f in os.listdir(folder) if f.startswith("face-"))
            incident["face"] = crops[0] if crops else None

        return incident

    def _write(self, incident: dict[str, Any]) -> None:
        folder = self._dir(incident["id"])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, INCIDENT_FILE)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(incident, f)
        os.replace(tmp, path)

    def image_path(self, incident_id: str, file_name: str) -> str:
        """Path for an incident image; creates the incident folder if needed."""
        folder = self._dir(incident_id)
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, file_name)

    def url(self, incident_id: str, file_name: str) -> str:
        return f"clips/unauthorized/{incident_id}/{file_name}"

    def record_detection(
        self,
        incident_id: str,
        *,
        is_new: bool,
        now: float,
        camera: str,
        event_id: str,
        reason: str,
        name: str | None,
        face_file: str | None,
    ) -> dict[str, Any]:
        """Create the incident or add a new tracked person (event) to it."""
        with self._lock:
            incident = None if is_new else self._read(incident_id)

            if incident is None:
                incident = {
                    "id": incident_id,
                    "reason": reason,
                    "name": name,
                    "first_seen": now,
                    "last_seen": now,
                    "face": face_file,
                    "cameras": [],
                    "events": [],
                    "sightings": [],
                }

            incident["last_seen"] = max(incident["last_seen"], now)
            if camera not in incident["cameras"]:
                incident["cameras"].append(camera)
            if event_id not in incident["events"]:
                incident["events"].append(event_id)
            # lets guards limited to this camera open the tracked person
            incident.setdefault("event_cameras", {})[event_id] = camera
            if face_file and not incident.get("face"):
                incident["face"] = face_file
            if face_file:
                # lets guards limited to this camera open the alert's photo
                incident.setdefault("faces", {})[face_file] = camera

            self._write(incident)
            return incident

    def add_sighting(
        self,
        incident_id: str,
        *,
        now: float,
        camera: str,
        event_id: str,
        file_name: str,
    ) -> None:
        with self._lock:
            incident = self._read(incident_id)
            if incident is None:
                return

            incident["last_seen"] = max(incident["last_seen"], now)
            if camera not in incident["cameras"]:
                incident["cameras"].append(camera)
            incident["sightings"].append(
                {
                    "timestamp": now,
                    "camera": camera,
                    "event_id": event_id,
                    "image": file_name,
                }
            )
            del incident["sightings"][:-MAX_SIGHTINGS]
            self._write(incident)

    def _read_handling(self, incident_id: str) -> dict[str, Any]:
        """Raises OSError or ValueError if the file exists but cannot be read."""
        path = os.path.join(self._dir(incident_id), HANDLING_FILE)
        try:
            with open(path, encoding="utf-8") as f:
                return {**_empty_handling(), **json.load(f)}
        except FileNotFoundError:
            return _empty_handling()

    def _with_handling(self, incident: dict[str, Any]) -> dict[str, Any]:
        try:
            handling = self._read_handling(incident["id"])
        except (OSError, ValueError):
            logger.exception("Cannot read the handling of incident %s", incident["id"])
            # never let a damaged file lead to evidence being deleted
            handling = {**_empty_handling(), "keep": True}
        handling["seen_again"] = (
            handling["status"] == STATUS_HANDLED
            and incident["last_seen"] > handling["updated"] + SEEN_AGAIN_AFTER
        )
        return {**incident, "handling": handling}

    def _change_handling(
        self, incident_id: str, user: str, changes: dict[str, Any], *entries: dict
    ) -> None:
        """Apply ``changes`` and add ``entries`` to the log. Hold the lock."""
        now = time.time()
        handling = self._read_handling(incident_id)
        if len(handling["log"]) + len(entries) > MAX_LOG:
            raise IncidentLogFull
        handling.update(changes)
        handling["log"].extend({"time": now, "user": user, **e} for e in entries)
        if "status" in changes:
            handling.update(user=user, updated=now)

        path = os.path.join(self._dir(incident_id), HANDLING_FILE)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(handling, f)
        os.replace(tmp, path)

    def set_status(
        self,
        incident_id: str,
        *,
        user: str,
        status: str,
        outcome: str | None = None,
        note: str | None = None,
    ) -> None:
        """Take on, close or reopen an incident. ``outcome`` is for closing."""
        entry = {"action": "status", "status": status}
        if outcome:
            entry["outcome"] = outcome
        if note:
            entry["text"] = note
        with self._lock:
            self._change_handling(
                incident_id, user, {"status": status, "outcome": outcome}, entry
            )

    def add_note(self, incident_id: str, *, user: str, text: str) -> None:
        with self._lock:
            self._change_handling(
                incident_id, user, {}, {"action": "note", "text": text}
            )

    def set_keep(self, incident_id: str, *, user: str, keep: bool) -> None:
        """Protect an incident from ``cleanup``, or release it again."""
        with self._lock:
            if self._read_handling(incident_id)["keep"] != keep:
                self._change_handling(
                    incident_id,
                    user,
                    {"keep": keep},
                    {"action": "keep", "keep": keep},
                )

    def list(self, limit: int | None = 50) -> list[dict[str, Any]]:
        if not os.path.isdir(self.base_dir):
            return []

        incidents = []
        for entry in os.listdir(self.base_dir):
            if not _safe_id(entry):
                continue
            incident = self._read(entry)
            if incident:
                incidents.append(self._with_handling(incident))

        incidents.sort(key=lambda i: i.get("last_seen", 0), reverse=True)
        return incidents[:limit]

    def get(self, incident_id: str) -> dict[str, Any] | None:
        if not _safe_id(incident_id):
            return None
        incident = self._read(incident_id)
        return self._with_handling(incident) if incident else None

    def image_camera(self, incident_id: str, file_name: str) -> str | None:
        """Camera a photo was taken on; None if that was not recorded."""
        incident = self._read(incident_id) if _safe_id(incident_id) else None
        if incident is None:
            return None
        if camera := incident.get("faces", {}).get(file_name):
            return str(camera)
        return next(
            (s["camera"] for s in incident["sightings"] if s["image"] == file_name),
            None,
        )

    def delete(self, incident_id: str) -> bool:
        if not _safe_id(incident_id):
            return False
        folder = os.path.join(self.base_dir, incident_id)
        if not os.path.isdir(folder):
            return False
        shutil.rmtree(folder, ignore_errors=True)
        return True

    def cleanup(self, retain_days: int, now: float | None = None) -> int:
        """Delete incidents not seen for ``retain_days``; return how many.

        Incidents marked to be kept stay."""
        now = now or time.time()
        removed = 0
        for incident in self.list(limit=None):
            if now - incident.get("last_seen", now) > retain_days * 86400:
                # read again: a guard may have marked it while this loop ran
                if self._with_handling(incident)["handling"]["keep"]:
                    continue
                if self.delete(incident["id"]):
                    removed += 1
        return removed
