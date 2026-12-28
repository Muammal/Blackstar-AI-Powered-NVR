"""Black Star: on-disk record of unauthorized-person incidents.

Layout under ``/media/frigate/clips/unauthorized``::

    <incident_id>/incident.json   metadata and sighting timeline
    <incident_id>/face.webp       face crop that raised the first alert
    <incident_id>/<ts>-<camera>.jpg  tracking photos (one per interval)

The face processor writes; the API reads. Images are served by the web
server under ``/clips/unauthorized/...``.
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
MAX_SIGHTINGS = 2000


def _safe_id(incident_id: str) -> bool:
    return bool(incident_id) and all(c.isalnum() or c in "-_" for c in incident_id)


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

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        if not os.path.isdir(self.base_dir):
            return []

        incidents = []
        for entry in os.listdir(self.base_dir):
            if not _safe_id(entry):
                continue
            incident = self._read(entry)
            if incident:
                incidents.append(incident)

        incidents.sort(key=lambda i: i.get("last_seen", 0), reverse=True)
        return incidents[:limit]

    def get(self, incident_id: str) -> dict[str, Any] | None:
        if not _safe_id(incident_id):
            return None
        return self._read(incident_id)

    def face_camera(self, incident_id: str, file_name: str) -> str | None:
        """Camera a face photo was taken on; None if that was not recorded."""
        incident = self.get(incident_id)
        return incident.get("faces", {}).get(file_name) if incident else None

    def delete(self, incident_id: str) -> bool:
        if not _safe_id(incident_id):
            return False
        folder = os.path.join(self.base_dir, incident_id)
        if not os.path.isdir(folder):
            return False
        shutil.rmtree(folder, ignore_errors=True)
        return True

    def cleanup(self, retain_days: int, now: float | None = None) -> int:
        """Delete incidents not seen for ``retain_days``; return how many."""
        now = now or time.time()
        removed = 0
        for incident in self.list(limit=100000):
            if now - incident.get("last_seen", now) > retain_days * 86400:
                if self.delete(incident["id"]):
                    removed += 1
        return removed
