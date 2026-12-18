"""Black Star: unauthorized-person alerts, tracking photos and incidents.

Used by the face processor. For every face result it decides (via
``UnauthorizedTracker``) whether the person is unauthorized; when they are it
labels the tracked object, groups the sighting into an incident, notifies the
UI / push / MQTT / webhook, and then saves a photo of the person every
``snapshot_interval`` seconds for as long as they are visible.
"""

import base64
import json
import logging
import threading
import time
from typing import Any

import cv2
import numpy as np
import requests

from frigate.comms.event_metadata_updater import (
    EventMetadataPublisher,
    EventMetadataTypeEnum,
)
from frigate.comms.inter_process import InterProcessRequestor
from frigate.config import FrigateConfig
from frigate.data_processing.common.face.access import FaceAccessStore
from frigate.data_processing.common.face.incidents import IncidentStore
from frigate.data_processing.common.face.model import FaceRecognizer
from frigate.data_processing.common.face.ntfy import send_ntfy
from frigate.data_processing.common.face.unauthorized import (
    REASON_SPOOF,
    REASON_UNKNOWN,
    AlertAction,
    IncidentLinker,
    UnauthorizedTracker,
    unauthorized_label,
)

logger = logging.getLogger(__name__)

TOPIC = "unauthorized_person"
CLEANUP_EVERY = 3600
MAX_SNAPSHOT_WIDTH = 1280
RED = (0, 0, 255)  # BGR


def _post_webhook(url: str, payload: dict[str, Any]) -> None:
    try:
        response = requests.post(url, json=payload, timeout=10)
        if not response.ok:
            logger.warning(
                f"Unauthorized person webhook returned HTTP {response.status_code}"
            )
    except requests.RequestException as e:
        logger.warning(f"Unauthorized person webhook failed: {e}")


class UnauthorizedMonitor:
    def __init__(
        self,
        config: FrigateConfig,
        requestor: InterProcessRequestor,
        sub_label_publisher: EventMetadataPublisher,
        recognizer: FaceRecognizer,
    ) -> None:
        self.config = config
        self.requestor = requestor
        self.sub_label_publisher = sub_label_publisher
        self.recognizer = recognizer
        self.tracker = UnauthorizedTracker()
        self.linker = IncidentLinker()
        self.access = FaceAccessStore()
        self.incidents = IncidentStore()

        # retention runs on a timer, not only when a new alert arrives, so a
        # quiet site still deletes old face crops and tracking photos
        threading.Thread(
            target=self._cleanup_loop, name="unauthorized_cleanup", daemon=True
        ).start()

    @property
    def settings(self):  # type: ignore[no-untyped-def]
        # read live so runtime config updates apply immediately
        return self.config.face_recognition.unauthorized_alerts

    # -- hooks called by the face processor ---------------------------------

    def name_authorized(self, name: str | None, now: float) -> bool:
        """False when ``name`` must not be shown as recognized (inactive access)."""
        if not self.settings.enabled or not name or name == "unknown":
            return True
        return self.access.status(name, now) is None

    def keep_identifying(self, object_id: str) -> bool:
        """Flagged people are not a 'recognition'; keep trying to identify them."""
        return self.tracker.is_flagged(object_id)

    def on_face(
        self,
        object_id: str,
        camera: str,
        name: str,
        score: float,
        face_frame: np.ndarray,
        now: float,
        spoof: bool = False,
    ) -> None:
        """``spoof``: the liveness check judged this person's face to be a photo or screen."""
        settings = self.settings
        if not settings.enabled:
            return

        confident = name not in ("", "unknown") and (
            score >= self.config.face_recognition.recognition_threshold
        )
        access_reason = self.access.status(name, now) if confident else None
        if confident and spoof and access_reason is None:
            access_reason = REASON_SPOOF

        decision = self.tracker.record_face(
            object_id,
            camera,
            name,
            score,
            now,
            access_reason=access_reason,
            recognition_threshold=self.config.face_recognition.recognition_threshold,
            min_unknown_faces=settings.min_unknown_faces,
            cooldown=settings.cooldown,
        )

        if decision.action == AlertAction.none or decision.reason is None:
            return

        label = unauthorized_label(decision.reason, decision.name, settings.sub_label)

        # show it on the person in Live, Review and Explore; a later confident
        # match to an authorized person replaces it with their name
        self.sub_label_publisher.publish(
            (object_id, label, score), EventMetadataTypeEnum.sub_label.value
        )

        incident_id, is_new = self._link_incident(
            decision.reason, decision.name, face_frame, now
        )
        self.tracker.set_incident(object_id, incident_id)

        face_file = f"face-{object_id}.webp"
        try:
            # imwrite reports failure by returning False, not by raising
            if not cv2.imwrite(
                self.incidents.image_path(incident_id, face_file), face_frame
            ):
                raise OSError("imwrite returned False")
        except Exception as e:  # never let evidence saving break recognition
            logger.warning(f"Could not save unauthorized face crop: {e}")
            face_file = ""

        incident = self.incidents.record_detection(
            incident_id,
            is_new=is_new,
            now=now,
            camera=camera,
            event_id=object_id,
            reason=decision.reason,
            name=decision.name,
            face_file=face_file or None,
        )

        if decision.action == AlertAction.suppressed:
            logger.info(
                f"{label} on {camera} ({object_id}); notification suppressed by cooldown."
            )
            return

        state = self.tracker.state(object_id)
        payload = {
            "type": TOPIC,
            "id": object_id,
            "camera": camera,
            "timestamp": now,
            "reason": decision.reason,
            "name": decision.name,
            "label": label,
            "score": round(float(score), 3),
            "unknown_faces": state.unknown_faces if state else 0,
            "incident_id": incident_id,
            "incident_cameras": incident.get("cameras", []),
            "image": self.incidents.url(incident_id, face_file) if face_file else "",
        }

        logger.warning(
            f"{label} on {camera} (event {object_id}, incident {incident_id}, reason {decision.reason})."
        )

        # the dispatcher relays this to the web UI, push notifications and MQTT
        self.requestor.send_data(TOPIC, json.dumps(payload))

        ok, jpg = cv2.imencode(".jpg", face_frame)
        face_jpg = jpg.tobytes() if ok else b""

        if settings.webhook_url:
            webhook_payload = dict(payload)
            if face_jpg:
                webhook_payload["image_jpeg_base64"] = base64.b64encode(
                    face_jpg
                ).decode("ascii")
            threading.Thread(
                target=_post_webhook,
                args=(settings.webhook_url, webhook_payload),
                name="unauthorized_webhook",
                daemon=True,
            ).start()

        if settings.ntfy_url:
            camera_config = self.config.cameras.get(camera)
            camera_name = (
                getattr(camera_config, "friendly_name", None)
                or camera.replace("_", " ").title()
            )
            threading.Thread(
                target=send_ntfy,
                args=(settings.ntfy_url, payload, camera_name, face_jpg),
                kwargs={
                    "priority": settings.ntfy_priority,
                    "token": settings.ntfy_token,
                    "public_url": settings.public_url,
                },
                name="unauthorized_ntfy",
                daemon=True,
            ).start()

    def on_frame(
        self, obj_data: dict[str, Any], yuv_frame: np.ndarray, now: float
    ) -> None:
        """Save a tracking photo of a flagged person every ``snapshot_interval``."""
        settings = self.settings
        object_id = obj_data.get("id", "")

        if not settings.enabled or not self.tracker.snapshot_due(
            object_id, now, settings.snapshot_interval
        ):
            return

        state = self.tracker.state(object_id)
        if state is None or state.incident_id is None:
            return

        camera = obj_data["camera"]
        try:
            frame = cv2.cvtColor(yuv_frame, cv2.COLOR_YUV2BGR_I420)
            box = obj_data.get("box")
            if box:
                x1, y1, x2, y2 = (int(v) for v in box)
                cv2.rectangle(frame, (x1, y1), (x2, y2), RED, 3)
                label = unauthorized_label(
                    state.reason or REASON_UNKNOWN, state.name, settings.sub_label
                )
                cv2.putText(
                    frame,
                    label,
                    (x1, max(20, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    RED,
                    2,
                )
            cv2.putText(
                frame,
                f"{camera}  {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}",
                (10, frame.shape[0] - 12),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 255, 255),
                2,
            )
            if frame.shape[1] > MAX_SNAPSHOT_WIDTH:
                scale = MAX_SNAPSHOT_WIDTH / frame.shape[1]
                frame = cv2.resize(
                    frame, (MAX_SNAPSHOT_WIDTH, int(frame.shape[0] * scale))
                )

            file_name = f"{now:.3f}-{camera}.jpg"
            if not cv2.imwrite(
                self.incidents.image_path(state.incident_id, file_name),
                frame,
                [int(cv2.IMWRITE_JPEG_QUALITY), 80],
            ):
                raise OSError("imwrite returned False")
        except Exception as e:
            logger.warning(f"Could not save unauthorized tracking photo: {e}")
            return

        self.linker.touch(state.incident_id, now)
        self.incidents.add_sighting(
            state.incident_id,
            now=now,
            camera=camera,
            event_id=object_id,
            file_name=file_name,
        )

    def forget(self, object_id: str) -> None:
        self.tracker.forget(object_id)

    # -- internals -----------------------------------------------------------

    def _link_incident(
        self, reason: str, name: str | None, face_frame: np.ndarray, now: float
    ) -> tuple[str, bool]:
        window = self.settings.link_window * 60

        if reason != REASON_UNKNOWN:
            return self.linker.assign(now, window=window, name=name)

        embedding = None
        try:
            embedding = self.recognizer.embed(face_frame)
        except Exception as e:
            logger.debug(f"Could not embed unauthorized face for linking: {e}")

        return self.linker.assign(
            now,
            window=window,
            embedding=embedding,
            similarity=self.recognizer.face_similarity,
            threshold=self.config.face_recognition.unknown_score,
        )

    def _cleanup_loop(self) -> None:
        """Delete incidents older than ``retain_days``: at start-up, then hourly."""
        while True:
            try:
                removed = self.incidents.cleanup(self.settings.retain_days)
                if removed:
                    logger.info(f"Deleted {removed} expired unauthorized incidents.")
            except Exception as e:
                logger.warning(f"Unauthorized incident cleanup failed: {e}")
            time.sleep(CLEANUP_EVERY)
