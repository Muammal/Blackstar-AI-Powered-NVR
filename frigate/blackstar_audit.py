"""Black Star audit log: who signed in, viewed footage or incidents, or changed
people, users or settings.

Three places feed it, so individual API handlers do not have to:

- ``capture`` runs before every API route and notes what the request is about
  (see ``RULES``); ``finish`` runs after it and stores the entry with the result.
- ``finish`` also sees nginx's ``/auth`` check, which covers the files nginx
  serves itself: recordings, exports, face photos and incident photos.
- ``record_command`` covers commands sent over the websocket, such as switching
  a camera's recording off.

Opening something is a "view": players and pages repeat the same request many
times, so a view is stored once, and again only after a break or an hour.

Request bodies are never stored, only the fields picked out in ``RULES``: they
hold passwords. Entries cannot be changed or deleted through the app; they are
removed after ``BLACKSTAR_AUDIT_DAYS`` days (default 365, 0 keeps them forever).
"""

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any, NamedTuple

from fastapi import Request
from joserfc import jwt
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from frigate.api.auth import get_remote_addr
from frigate.api.media_auth import normalize_request_path, split_request_uri
from frigate.models import AuditLog, User
from frigate.util.builtin import flatten_config_data

logger = logging.getLogger(__name__)

OK = "ok"
DENIED = "denied"
FAILED = "failed"

DEFAULT_RETAIN_DAYS = 365
PRUNE_INTERVAL = 24 * 60 * 60

# a repeated view is stored again after this long without a request, or after
# this long in total
VIEW_GAP = 10 * 60
VIEW_REPEAT = 60 * 60

MAX_CHANGED_KEYS = 10

# what a rule returns: the target (a person, user, camera...) and extra details
Described = tuple[str, dict[str, Any]]


class Rule(NamedTuple):
    action: str
    # (path parameters, JSON body, query parameters) -> target and details
    describe: Callable[[dict[str, Any], dict[str, Any], dict[str, str]], Described]
    is_view: bool = False
    has_json: bool = False


def _nothing(*_: Any) -> Described:
    return "", {}


def _param(name: str) -> Callable[..., Described]:
    return lambda p, b, q: (str(p.get(name, "")), {})


def _count(key: str, param: str | None = None) -> Callable[..., Described]:
    return lambda p, b, q: (
        str(p.get(param, "")) if param else "",
        {"count": len(b.get(key) or [])},
    )


def _period(start: str, end: str) -> Callable[..., Described]:
    return lambda p, b, q: (
        str(p.get("camera_name", "")),
        {"start": _number(p.get(start)), "end": _number(p.get(end))},
    )


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _describe_access(p: dict, b: dict, q: dict) -> Described:
    start, end = _number(b.get("valid_from")), _number(b.get("valid_until"))
    if start is None and end is None:
        return str(p["name"]), {"permanent": True}
    return str(p["name"]), {"start": start, "end": end}


def _describe_batch_export(p: dict, b: dict, q: dict) -> Described:
    items = [i for i in b.get("items") or [] if isinstance(i, dict)]
    cameras = sorted({str(i.get("camera")) for i in items})
    return ", ".join(cameras), {"count": len(items)}


def _describe_recordings_delete(p: dict, b: dict, q: dict) -> Described:
    return q.get("cameras", "all"), {
        "start": _number(p.get("start")),
        "end": _number(p.get("end")),
    }


def _describe_camera_set(p: dict, b: dict, q: dict) -> Described:
    setting = "/".join(filter(None, [p.get("feature"), p.get("sub_command")]))
    return str(p["camera_name"]), {"setting": setting, "value": b.get("value")}


def _describe_config(p: dict, b: dict, q: dict) -> Described:
    # names of the changed settings only: the values can be passwords
    data = b.get("config_data")
    keys = list(q) or list(flatten_config_data(data) if isinstance(data, dict) else [])
    changed = ", ".join(keys[:MAX_CHANGED_KEYS])
    if len(keys) > MAX_CHANGED_KEYS:
        changed += f" (+{len(keys) - MAX_CHANGED_KEYS})"
    return "", {"changed": changed}


LOGIN = Rule("session.login", _nothing, has_json=True)
LOGOUT = Rule("session.logout", _nothing)

# (method, route) -> what to store. Routes are the templates used in frigate/api.
RULES: dict[tuple[str, str], Rule] = {
    ("POST", "/login"): LOGIN,
    ("GET", "/logout"): LOGOUT,
    # users
    ("POST", "/users"): Rule(
        "user.create",
        lambda p, b, q: (str(b.get("username", "")), {"role": b.get("role")}),
        has_json=True,
    ),
    ("DELETE", "/users/{username}"): Rule("user.delete", _param("username")),
    ("PUT", "/users/{username}/password"): Rule("user.password", _param("username")),
    ("PUT", "/users/{username}/role"): Rule(
        "user.role",
        lambda p, b, q: (str(p["username"]), {"role": b.get("role")}),
        has_json=True,
    ),
    # Face Library
    ("GET", "/faces/access"): Rule("face.view", _nothing, is_view=True),
    ("POST", "/faces/{name}/create"): Rule("face.create", _param("name")),
    ("POST", "/faces/{name}/register"): Rule("face.enroll", _param("name")),
    ("POST", "/faces/train/{name}/classify"): Rule("face.enroll", _param("name")),
    ("POST", "/faces/recognize"): Rule("face.search", _nothing),
    ("POST", "/faces/{name}/reclassify"): Rule(
        "face.move",
        lambda p, b, q: (str(p["name"]), {"new_name": b.get("new_name")}),
        has_json=True,
    ),
    ("PUT", "/faces/{old_name}/rename"): Rule(
        "face.rename",
        lambda p, b, q: (str(p["old_name"]), {"new_name": b.get("new_name")}),
        has_json=True,
    ),
    ("POST", "/faces/{name}/delete"): Rule(
        "face.delete", _count("ids", "name"), has_json=True
    ),
    ("PUT", "/faces/{name}/access"): Rule(
        "face.access", _describe_access, has_json=True
    ),
    # unauthorized-person incidents
    ("GET", "/unauthorized/incidents"): Rule("incident.list", _nothing, is_view=True),
    ("GET", "/unauthorized/incidents/{incident_id}"): Rule(
        "incident.view", _param("incident_id"), is_view=True
    ),
    ("DELETE", "/unauthorized/incidents/{incident_id}"): Rule(
        "incident.delete", _param("incident_id")
    ),
    ("PUT", "/unauthorized/incidents/{incident_id}/status"): Rule(
        "incident.status",
        lambda p, b, q: (
            str(p["incident_id"]),
            {"status": b.get("status"), "outcome": b.get("outcome")},
        ),
        has_json=True,
    ),
    # the text stays with the incident, so that it is deleted with it
    ("POST", "/unauthorized/incidents/{incident_id}/notes"): Rule(
        "incident.note", _param("incident_id")
    ),
    ("PUT", "/unauthorized/incidents/{incident_id}/keep"): Rule(
        "incident.keep",
        lambda p, b, q: (str(p["incident_id"]), {"value": b.get("keep")}),
        has_json=True,
    ),
    # footage (playback itself goes through nginx, see _describe_media)
    ("GET", "/{camera_name}/start/{start_ts}/end/{end_ts}/clip.mp4"): Rule(
        "footage.download", _period("start_ts", "end_ts"), is_view=True
    ),
    ("GET", "/events/{event_id}/clip.mp4"): Rule(
        "footage.download", _param("event_id"), is_view=True
    ),
    ("GET", "/review/{review_id}/clip.mp4"): Rule(
        "footage.download", _param("review_id"), is_view=True
    ),
    ("GET", "/{camera_name}/{label}/clip.mp4"): Rule(
        "footage.download", _param("camera_name"), is_view=True
    ),
    ("GET", "/cases/{case_id}/download"): Rule(
        "footage.download", _param("case_id"), is_view=True
    ),
    ("POST", "/export/{camera_name}/start/{start_time}/end/{end_time}"): Rule(
        "footage.export", _period("start_time", "end_time")
    ),
    ("POST", "/export/custom/{camera_name}/start/{start_time}/end/{end_time}"): Rule(
        "footage.export", _period("start_time", "end_time")
    ),
    ("POST", "/exports/batch"): Rule(
        "footage.export", _describe_batch_export, has_json=True
    ),
    ("POST", "/exports/delete"): Rule(
        "footage.export_delete", _count("ids"), has_json=True
    ),
    ("DELETE", "/cases/{case_id}"): Rule("footage.case_delete", _param("case_id")),
    ("DELETE", "/recordings/start/{start}/end/{end}"): Rule(
        "footage.delete", _describe_recordings_delete
    ),
    ("POST", "/reviews/delete"): Rule("footage.delete", _count("ids"), has_json=True),
    ("DELETE", "/events/{event_id}"): Rule("footage.event_delete", _param("event_id")),
    ("DELETE", "/events/"): Rule(
        "footage.event_delete", _count("event_ids"), has_json=True
    ),
    ("POST", "/events/{event_id}/sub_label"): Rule(
        "footage.event_label",
        lambda p, b, q: (str(p["event_id"]), {"new_name": b.get("subLabel")}),
        has_json=True,
    ),
    # settings
    ("PUT", "/config/set"): Rule("system.config", _describe_config, has_json=True),
    ("POST", "/config/save"): Rule("system.config_file", _nothing),
    ("PUT", "/go2rtc/streams/{stream_name}"): Rule(
        "system.stream", _param("stream_name")
    ),
    ("DELETE", "/go2rtc/streams/{stream_name}"): Rule(
        "system.stream_delete", _param("stream_name")
    ),
    ("DELETE", "/cameras/{camera_name}"): Rule(
        "system.camera_delete", _param("camera_name")
    ),
    ("PUT", "/camera/{camera_name}/set/{feature}"): Rule(
        "system.camera_set", _describe_camera_set, has_json=True
    ),
    ("PUT", "/camera/{camera_name}/set/{feature}/{sub_command}"): Rule(
        "system.camera_set", _describe_camera_set, has_json=True
    ),
    ("POST", "/media/sync"): Rule("system.media_sync", _nothing),
    ("POST", "/restart"): Rule("system.restart", _nothing),
    # the log itself
    ("GET", "/audit"): Rule("audit.view", _nothing, is_view=True),
    ("GET", "/audit/export"): Rule("audit.export", _nothing),
}

CATEGORIES = sorted({rule.action.split(".")[0] for rule in RULES.values()})

_lock = threading.Lock()
_views: dict[tuple[str, ...], tuple[float, float]] = {}  # key -> stored at, last seen
_last_prune = 0.0


def retain_days() -> float:
    raw = os.environ.get("BLACKSTAR_AUDIT_DAYS", "").strip()
    if not raw:
        return DEFAULT_RETAIN_DAYS
    try:
        days = float(raw)
        if days >= 0:
            return days
    except ValueError:
        pass
    logger.warning(
        "BLACKSTAR_AUDIT_DAYS is not a number of days, using %s", DEFAULT_RETAIN_DAYS
    )
    return DEFAULT_RETAIN_DAYS


def _prune(now: float) -> None:
    global _last_prune
    with _lock:
        if now - _last_prune < PRUNE_INTERVAL:
            return
        _last_prune = now

    days = retain_days()
    if days > 0:
        AuditLog.delete().where(AuditLog.timestamp < now - days * 86400).execute()


def record(
    *,
    user: str,
    action: str,
    role: str = "",
    ip: str = "",
    target: str = "",
    detail: dict[str, Any] | None = None,
    result: str = OK,
) -> None:
    """Store one entry. A failure is logged and never breaks the user's request."""
    now = time.time()
    try:
        AuditLog.insert(
            timestamp=now,
            user=user[:100],
            role=role[:100],
            ip=ip[:45],
            action=action,
            target=target[:255],
            detail={
                k: v[:500] if isinstance(v, str) else v
                for k, v in (detail or {}).items()
                if v is not None and v != ""
            },
            result=result,
        ).execute()
        _prune(now)
    except Exception:
        logger.exception("Audit log entry lost: %s by %s", action, user)


def _is_repeat(key: tuple[str, ...]) -> bool:
    """True if this view was stored recently, and remember that it was seen."""
    now = time.time()
    with _lock:
        stored, seen = _views.get(key, (0.0, 0.0))
        if now - seen < VIEW_GAP and now - stored < VIEW_REPEAT:
            _views[key] = (stored, now)
            return True
        _views[key] = (now, now)
        if len(_views) > 5000:
            for old in [k for k, v in _views.items() if now - v[1] >= VIEW_GAP]:
                del _views[old]
        return False


def _seen_recently(key: tuple[str, ...]) -> bool:
    with _lock:
        return time.time() - _views.get(key, (0.0, 0.0))[1] < VIEW_GAP


def _client_ip(request: Any) -> str:
    try:
        return str(get_remote_addr(request))
    except Exception:
        return request.client.host if request.client else ""


def _result(status: int) -> str:
    if status < 400:
        return OK
    return DENIED if status in (401, 403, 429) else FAILED


# --------------------------------------------------------------- API requests


async def capture(request: Request) -> None:
    """App-wide dependency. Runs before the permission checks, so that refused
    attempts are stored too."""
    route = request.scope.get("route")
    rule = RULES.get((request.method, getattr(route, "path", "")))
    if rule is None:
        return

    body: Any = {}
    if rule.has_json:
        try:
            body = await request.json()  # already read and cached by FastAPI
        except Exception:
            body = {}
    if not isinstance(body, dict):
        body = {}

    try:
        target, detail = rule.describe(
            dict(request.path_params), body, dict(request.query_params)
        )
    except Exception:
        logger.exception("Audit log could not describe %s", rule.action)
        target, detail = "", {}

    request.state.audit = (rule, target, detail)
    if rule is LOGIN:
        request.state.audit_login = str(body.get("user", ""))


async def finish(request: Request, status: int) -> None:
    """Called after every request; stores an entry if the request needs one."""
    if hasattr(request.state, "audit"):
        await run_in_threadpool(_finish_api, request, status)
    elif request.url.path == "/auth" and hasattr(request.state, "audit_user"):
        media = _describe_media(request.headers.get("x-original-url", ""))
        if media is not None:
            await run_in_threadpool(_finish_media, request, status, *media)


def _finish_api(request: Request, status: int) -> None:
    rule, target, detail = request.state.audit
    result = _result(status)
    ip = _client_ip(request)

    # nginx does not check these two routes, so the Remote-User header could be
    # made up by the client
    if rule is LOGIN:
        _finish_login(request.state.audit_login, ip, status, result)
        return
    if rule is LOGOUT:
        user, role = _session_user(request)
        if user:
            record(user=user, role=role, ip=ip, action=rule.action)
        return

    user = request.headers.get("remote-user", "")
    role = request.headers.get("remote-role", "")
    if rule.is_view:
        if result == FAILED:
            return
        if _is_repeat((user, rule.action, target, str(detail), result)):
            return

    record(
        user=user,
        role=role,
        ip=ip,
        action=rule.action,
        target=target,
        detail=detail,
        result=result,
    )


def _finish_login(name: str, ip: str, status: int, result: str) -> None:
    # someone hammering the login page must not be able to flood the log
    if status == 429 and _is_repeat((ip, "login-limit")):
        return
    try:
        known = User.get_or_none(User.username == name)
    except Exception:
        known = None
    if known is None:
        # not stored as typed: people type their password in the wrong field
        record(user="", ip=ip, action="session.login", result=result)
        return
    record(
        user=known.username,
        role=known.role,
        ip=ip,
        action="session.login",
        result=result,
    )


def _session_user(request: Request) -> tuple[str, str]:
    cookie = request.cookies.get(request.app.frigate_config.auth.cookie_name)
    if not cookie or request.app.jwt_token is None:
        return "", ""
    try:
        claims = jwt.decode(cookie, request.app.jwt_token).claims
        return str(claims.get("sub", "")), str(claims.get("role", ""))
    except Exception:
        return "", ""


# ------------------------------------------------------ files served by nginx

_VOD_PERIOD = re.compile(
    r"^/vod/(?:clip/)?(?P<camera>[^/]+)/start/(?P<start>[\d.]+)/end/(?P<end>[\d.]+)(?:/|$)"
)
_VOD_EVENT = re.compile(r"^/vod/event/(?P<event>[^/]+)")
_VOD_HOUR = re.compile(r"^/vod/(?P<hour>\d{4}-\d{2}/\d{2}/\d{2})/(?P<camera>[^/]+)")
_RECORDING = re.compile(r"^/recordings/(?P<file>[^/]+/[^/]+/(?P<camera>[^/]+)/.+)$")
_EXPORT = re.compile(r"^/exports/(?P<file>[^/]+\.mp4)$")
_INCIDENT = re.compile(
    r"^/clips/unauthorized(?:/(?P<incident>[^/]+))?(?:/(?P<file>[^/]+))?$",
    re.IGNORECASE,
)

# action, target, details, and what makes it "the same view"
Media = tuple[str, str, dict[str, Any], str]


def _describe_media(original_url: str) -> Media | None:
    path = normalize_request_path(split_request_uri(original_url)[0])

    if path.startswith("/vod/"):
        if m := _VOD_PERIOD.match(path):
            start, end = _number(m["start"]), _number(m["end"])
            # moving along the timeline asks for many short periods
            hour = str(int(start // 3600)) if start is not None else ""
            return "footage.view", m["camera"], {"start": start, "end": end}, hour
        if m := _VOD_EVENT.match(path):
            return "footage.view", m["event"], {}, ""
        if m := _VOD_HOUR.match(path):
            return "footage.view", m["camera"], {"file": m["hour"]}, m["hour"]
        return None
    if m := _RECORDING.match(path):
        return "footage.view", m["camera"], {"file": m["file"]}, m["file"]
    if m := _EXPORT.match(path):
        return "footage.export_view", m["file"], {}, ""
    # nginx also lists these folders, and the names in them are personal data
    # (any capitalisation: Windows storage opens /clips/FACES too)
    if (path.lower() + "/").startswith("/clips/faces/"):
        return "face.view", "", {}, ""
    if m := _INCIDENT.match(path):
        if m["incident"] is None:
            return "incident.list", "", {}, ""
        if (m["file"] or "").startswith("face"):
            return "incident.photos", "", {}, ""
        return "incident.view", m["incident"], {}, ""
    return None


def _finish_media(
    request: Request,
    status: int,
    action: str,
    target: str,
    detail: dict[str, Any],
    same: str,
) -> None:
    user, role = request.state.audit_user
    result = _result(status)
    # face.view and incident.view use the same key as their API routes, so
    # opening the page and loading its photos is one entry
    if _is_repeat((user, action, target, same or str({}), result)):
        return
    # the incident list shows these photos itself
    if action == "incident.photos" and _seen_recently(
        (user, "incident.list", "", str({}), OK)
    ):
        return
    record(
        user=user,
        role=role,
        ip=_client_ip(request),
        action=action,
        target=target,
        detail=detail,
        result=result,
    )


# --------------------------------------------------------- websocket commands


class _WebSocketRequest:
    """What get_remote_addr needs, from a websocket's WSGI environment."""

    client = None

    def __init__(self, environ: dict[str, Any], config: Any) -> None:
        forwarded = environ.get("HTTP_X_FORWARDED_FOR", "")
        self.headers = Headers({"x-forwarded-for": forwarded} if forwarded else {})
        self.app = type("App", (), {"frigate_config": config})


def record_command(
    environ: dict[str, Any], config: Any, topic: Any, payload: Any, allowed: bool
) -> None:
    """Store a command sent over the websocket. Moving a camera (ptz) is not stored."""
    if not isinstance(topic, str):
        return

    parts = topic.split("/")
    detail: dict[str, Any] = {}
    if topic == "restart":
        action, target = "system.restart", ""
    elif len(parts) >= 2 and parts[-1] in ("set", "suspend"):
        action, target = "system.camera_set", parts[0]
        setting = parts[1:-1] if parts[-1] == "set" else parts[1:]
        if not setting:  # "profile/set" and "notifications/set" are system-wide
            target, setting = "*", [parts[0]]
        detail = {"setting": "/".join(setting), "value": str(payload)[:100]}
    else:
        return

    record(
        user=environ.get("HTTP_REMOTE_USER", ""),
        role=environ.get("HTTP_REMOTE_ROLE", ""),
        ip=_client_ip(_WebSocketRequest(environ, config)),
        action=action,
        target=target,
        detail=detail,
        result=OK if allowed else DENIED,
    )
