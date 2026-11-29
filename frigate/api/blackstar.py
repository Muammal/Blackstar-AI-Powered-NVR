"""Black Star API: face access periods and unauthorized-person incidents.

All routes are admin-only (the app-wide default)."""

import logging
import os
import threading
import time

import cv2
import numpy as np
from fastapi import APIRouter, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from frigate.const import FACE_DIR
from frigate.data_processing.common.face.access import (
    FaceAccessStore,
    access_status,
)
from frigate.data_processing.common.face.incidents import IncidentStore
from frigate.data_processing.common.face.pose import FacePoseAnalyzer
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
