"""Black Star API: face access periods, unauthorized-person incidents and the
audit log.

All routes are admin-only (the app-wide default)."""

import csv
import datetime
import io
import logging
import os
import threading
import time
from collections.abc import Iterator
from typing import Any, Literal

import cv2
import numpy as np
from fastapi import APIRouter, Depends, Query, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from frigate.api.auth import require_role
from frigate.blackstar_audit import CATEGORIES, retain_days
from frigate.const import FACE_DIR
from frigate.data_processing.common.face.access import (
    FaceAccessStore,
    access_status,
)
from frigate.data_processing.common.face.incidents import IncidentStore
from frigate.data_processing.common.face.pose import FacePoseAnalyzer
from frigate.models import AuditLog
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


@router.get(
    "/unauthorized/incidents",
    summary="List unauthorized-person incidents",
    description="Most recent first. Each incident groups the sightings of one unauthorized person across cameras, with tracking photos.",
)
def list_incidents(limit: int = 50):
    return JSONResponse(content=incident_store.list(limit=max(1, min(limit, 500))))


@router.get(
    "/unauthorized/incidents/{incident_id}",
    summary="Get one unauthorized-person incident",
)
def get_incident(incident_id: str):
    incident = incident_store.get(incident_id)
    if incident is None:
        return JSONResponse(
            status_code=404, content={"success": False, "message": "Not found."}
        )
    return JSONResponse(content=incident)


@router.delete(
    "/unauthorized/incidents/{incident_id}",
    summary="Delete an unauthorized-person incident and its photos",
)
def delete_incident(incident_id: str):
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
