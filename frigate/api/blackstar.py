"""Black Star API: face access periods, unauthorized-person incidents and the
audit log.

Routes are admin-only (the app-wide default), except for incidents: everybody
sees and handles those of the cameras they have access to."""

import csv
import datetime
import io
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from typing import Annotated, Any, Literal

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, StringConstraints

from frigate.api.auth import allow_any_authenticated, require_role
from frigate.blackstar_audit import CATEGORIES, retain_days
from frigate.const import FACE_DIR
from frigate.data_processing.common.face.access import (
    FaceAccessStore,
    access_status,
)
from frigate.data_processing.common.face.incidents import (
    MAX_LOG,
    STATUS_HANDLED,
    IncidentLogFull,
    IncidentStore,
    is_open,
    limit_to_cameras,
)
from frigate.data_processing.common.face.pose import FacePoseAnalyzer
from frigate.models import AuditLog, User
from frigate.util.path import sanitize_path_component

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Black Star"])

access_store = FaceAccessStore()
incident_store = IncidentStore()

# the OpenCV detector is not thread safe; API requests run on a thread pool
_pose_lock = threading.Lock()
_pose_analyzer: FacePoseAnalyzer | None = None


class FaceAccessBody(BaseModel):
    valid_from: float | None = None
    valid_until: float | None = None


def _face_names() -> set[str]:
    if not os.path.isdir(FACE_DIR):
        return set()
    return {
        name
        for name in os.listdir(FACE_DIR)
        if name != "train" and os.path.isdir(os.path.join(FACE_DIR, name))
    }


@router.get(
    "/faces/access",
    summary="Get access periods for Face Library people",
    description="Returns each person with a temporary access period and whether it is active now. People not listed are permanently authorized.",
)
def get_face_access():
    now = time.time()
    names = _face_names()
    content = {
        name: {**window, "status": access_status(window, now) or "active"}
        for name, window in access_store.all().items()
        if name in names
    }
    return JSONResponse(content=content)


@router.put(
    "/faces/{name}/access",
    summary="Set a person's access period",
    description="Sets the time window (Unix seconds) in which a person is authorized. Send both values as null to make them permanently authorized.",
)
def set_face_access(name: str, body: FaceAccessBody):
    if sanitize_path_component(name) is None:
        return JSONResponse(
            status_code=400, content={"success": False, "message": "Invalid name."}
        )

    if (
        body.valid_from is not None
        and body.valid_until is not None
        and body.valid_from >= body.valid_until
    ):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "The access period must end after it starts.",
            },
        )

    access_store.set(name, body.valid_from, body.valid_until)
    return JSONResponse(
        content={"success": True, "message": f"Access period saved for {name}."}
    )


@router.post(
    "/faces/enroll/analyze",
    summary="Analyze a frame for the guided face scan",
    description="Finds the main face in an image and returns its head pose (yaw, pitch), size, sharpness and how many faces are visible. Nothing is saved.",
)
def analyze_enroll_frame(file: UploadFile):
    global _pose_analyzer

    image = cv2.imdecode(np.frombuffer(file.file.read(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return JSONResponse(
            status_code=400, content={"success": False, "message": "Invalid image."}
        )

    with _pose_lock:
        if _pose_analyzer is None:
            try:
                _pose_analyzer = FacePoseAnalyzer()
            except FileNotFoundError:
                return JSONResponse(
                    status_code=503,
                    content={
                        "success": False,
                        "message": "Face detection model not downloaded yet. Enable face recognition and restart.",
                    },
                )
        result = _pose_analyzer.analyze(image)

    return JSONResponse(content={"success": True, **result})


NoteText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class IncidentStatusBody(BaseModel):
    status: Literal["new", "in_progress", "handled"]
    # confirmed: really unauthorized; authorized: allowed to be there;
    # mistake: the system was wrong
    outcome: Literal["confirmed", "authorized", "mistake"] | None = None
    note: NoteText | None = None


class IncidentNoteBody(BaseModel):
    text: NoteText


class IncidentKeepBody(BaseModel):
    keep: bool


def incident_cameras(request: Request) -> set[str] | None:
    """Cameras whose incidents this user may see; None means all, also ones that
    are no longer in the configuration."""
    role = request.headers.get("remote-role", "")
    if role == "admin":
        return None
    roles = request.app.frigate_config.auth.roles
    if role in roles and not roles[role]:
        return None
    return set(
        User.get_allowed_cameras(role, roles, set(request.app.frigate_config.cameras))
    )


IncidentCameras = Annotated[set[str] | None, Depends(incident_cameras)]


def visible_incident(incident_id: str, cameras: IncidentCameras) -> dict[str, Any]:
    incident = incident_store.get(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    if cameras is not None:
        incident = limit_to_cameras(incident, cameras)
        if incident is None:
            raise HTTPException(
                status_code=403, detail="Access denied to this incident's cameras."
            )
    return incident


VisibleIncident = Annotated[dict[str, Any], Depends(visible_incident)]


def _change_incident(
    incident_id: str, cameras: set[str] | None, change: Callable[[], None]
) -> JSONResponse:
    try:
        change()
    except IncidentLogFull:
        raise HTTPException(
            status_code=409, detail=f"An incident can have {MAX_LOG} entries at most."
        ) from None
    except FileNotFoundError:  # deleted in the meantime
        raise HTTPException(status_code=404, detail="Incident not found.") from None
    return JSONResponse(content=visible_incident(incident_id, cameras))


@router.get(
    "/unauthorized/incidents",
    dependencies=[Depends(allow_any_authenticated())],
    summary="List unauthorized-person incidents",
    description="Most recent first. Each incident groups the sightings of one unauthorized person across cameras, with tracking photos and how it was handled. Users limited to some cameras only get what those cameras saw. `view` selects incidents that still need attention, handled ones, or ones marked to be kept.",
)
def list_incidents(
    cameras: IncidentCameras,
    limit: int = 50,
    view: Literal["open", "handled", "kept"] | None = None,
):
    incidents = incident_store.list(limit=None)
    if view == "kept":
        incidents = [i for i in incidents if i["handling"]["keep"]]
    elif view:
        incidents = [i for i in incidents if is_open(i) == (view == "open")]
    if cameras is not None:
        limited = (limit_to_cameras(i, cameras) for i in incidents)
        incidents = [i for i in limited if i]
    return JSONResponse(content=incidents[: max(1, min(limit, 500))])


@router.get(
    "/unauthorized/incidents/{incident_id}",
    dependencies=[Depends(allow_any_authenticated())],
    summary="Get one unauthorized-person incident",
)
def get_incident(incident: VisibleIncident):
    return JSONResponse(content=incident)


@router.put(
    "/unauthorized/incidents/{incident_id}/status",
    dependencies=[Depends(allow_any_authenticated())],
    summary="Take on, close or reopen an incident",
    description="Closing (`handled`) needs an `outcome`: `confirmed` (really unauthorized), `authorized` (allowed to be there) or `mistake` (the system was wrong). The change is stored with the user's name and cannot be edited later.",
)
def set_incident_status(
    request: Request,
    incident: VisibleIncident,
    cameras: IncidentCameras,
    body: IncidentStatusBody,
):
    if (body.status == STATUS_HANDLED) != (body.outcome is not None):
        raise HTTPException(
            status_code=400, detail="An outcome is needed to close an incident only."
        )
    return _change_incident(
        incident["id"],
        cameras,
        lambda: incident_store.set_status(
            incident["id"],
            user=request.headers.get("remote-user", ""),
            status=body.status,
            outcome=body.outcome,
            note=body.note,
        ),
    )


@router.post(
    "/unauthorized/incidents/{incident_id}/notes",
    dependencies=[Depends(allow_any_authenticated())],
    summary="Add a note to an incident",
    description="Notes are stored with the user's name and the time, and cannot be changed or deleted.",
)
def add_incident_note(
    request: Request,
    incident: VisibleIncident,
    cameras: IncidentCameras,
    body: IncidentNoteBody,
):
    return _change_incident(
        incident["id"],
        cameras,
        lambda: incident_store.add_note(
            incident["id"], user=request.headers.get("remote-user", ""), text=body.text
        ),
    )


@router.put(
    "/unauthorized/incidents/{incident_id}/keep",
    dependencies=[Depends(allow_any_authenticated())],
    summary="Keep an incident past the retention period",
    description="A kept incident is not deleted automatically. Everybody who sees it can mark it; only an admin can release it. Recordings are not included.",
)
def keep_incident(
    request: Request,
    incident: VisibleIncident,
    cameras: IncidentCameras,
    body: IncidentKeepBody,
):
    if not body.keep and request.headers.get("remote-role") != "admin":
        raise HTTPException(
            status_code=403, detail="Only an admin can release a kept incident."
        )
    return _change_incident(
        incident["id"],
        cameras,
        lambda: incident_store.set_keep(
            incident["id"],
            user=request.headers.get("remote-user", ""),
            keep=body.keep,
        ),
    )


@router.delete(
    "/unauthorized/incidents/{incident_id}",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Delete an unauthorized-person incident and its photos",
    description="A kept incident has to be released first.",
)
def delete_incident(incident_id: str):
    incident = incident_store.get(incident_id)
    if incident and incident["handling"]["keep"]:
        return JSONResponse(
            status_code=409,
            content={
                "success": False,
                "message": "This incident is marked to be kept.",
            },
        )
    if not incident_store.delete(incident_id):
        return JSONResponse(
            status_code=404, content={"success": False, "message": "Not found."}
        )
    return JSONResponse(content={"success": True, "message": "Incident deleted."})


class AuditFilter(BaseModel):
    after: float | None = None
    before: float | None = None
    user: str | None = None
    category: str | None = None
    result: Literal["ok", "denied", "failed"] | None = None


def _audit_page(
    filters: AuditFilter, limit: int, before_id: int | None
) -> list[dict[str, Any]]:
    """Newest first, starting below ``before_id``."""
    query = AuditLog.select().order_by(AuditLog.id.desc()).limit(limit)
    if before_id is not None:
        query = query.where(AuditLog.id < before_id)
    if filters.after is not None:
        query = query.where(AuditLog.timestamp >= filters.after)
    if filters.before is not None:
        query = query.where(AuditLog.timestamp < filters.before)
    if filters.user is not None:
        query = query.where(AuditLog.user == filters.user)
    if filters.category:
        query = query.where(AuditLog.action.startswith(f"{filters.category}."))
    if filters.result:
        query = query.where(AuditLog.result == filters.result)
    return list(query.dicts())


@router.get(
    "/audit",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Read the audit log",
    description="Who signed in, viewed footage or incidents, or changed people, users or settings. Newest first; pass `next` back as `before_id` for the following page. Entries cannot be changed or deleted.",
)
def get_audit_log(
    filters: AuditFilter = Depends(),
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = None,
):
    entries = _audit_page(filters, limit + 1, before_id)
    more = len(entries) > limit
    entries = entries[:limit]
    return JSONResponse(
        content={"entries": entries, "next": entries[-1]["id"] if more else None}
    )


@router.get(
    "/audit/filters",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Users and categories to filter the audit log by",
)
def get_audit_filters():
    users = AuditLog.select(AuditLog.user).distinct().order_by(AuditLog.user)
    return JSONResponse(
        content={
            "users": [u.user for u in users],
            "categories": CATEGORIES,
            "retain_days": retain_days(),
        }
    )


def _csv_time(timestamp: float) -> str:
    local = datetime.datetime.fromtimestamp(timestamp).astimezone()
    return local.isoformat(sep=" ", timespec="seconds")


def _csv_cell(value: Any) -> str:
    # names come from users: stop a spreadsheet from running them as a formula
    text = str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _csv_detail(detail: dict[str, Any]) -> str:
    return "; ".join(
        f"{k}={_csv_time(v) if k in ('start', 'end') else v}" for k, v in detail.items()
    )


def _audit_csv(filters: AuditFilter) -> Iterator[str]:
    columns = ["time", "user", "role", "ip", "action", "target", "detail", "result"]
    yield "\ufeff" + ",".join(columns) + "\r\n"  # the BOM makes Excel read Arabic names

    before_id: int | None = None
    while entries := _audit_page(filters, 1000, before_id):
        before_id = entries[-1]["id"]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        for e in entries:
            row = [
                _csv_time(e["timestamp"]),
                *(e[c] for c in ("user", "role", "ip", "action", "target")),
                _csv_detail(e["detail"]),
                e["result"],
            ]
            writer.writerow([_csv_cell(cell) for cell in row])
        yield buffer.getvalue()


@router.get(
    "/audit/export",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Download the audit log as CSV",
    description="Takes the same filters as the audit log. Times are in the server's time zone.",
)
def export_audit_log(filters: AuditFilter = Depends()):
    name = f"audit-log-{datetime.date.today().isoformat()}.csv"
    return StreamingResponse(
        _audit_csv(filters),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
