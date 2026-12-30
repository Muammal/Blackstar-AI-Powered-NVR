"""Black Star: face recognition reports when it stops working."""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

# isort: off
# Load the embeddings package first, the same order the app imports it in.
import frigate.embeddings  # noqa: F401

# isort: on
from frigate.comms.detections_updater import DetectionSubscriber
from frigate.data_processing.real_time import face
from frigate.embeddings.maintainer import EmbeddingMaintainer
from frigate.stats.util import FACE_RECOGNITION_TIMEOUT, face_recognition_state


class TestHeartbeat(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 1000.0
        clock = SimpleNamespace(monotonic=lambda: self.now, time=lambda: self.now + 1e9)
        patcher = patch.object(face, "time", clock)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.recognizer = MagicMock()
        self.recognizer.health.return_value = "ok"
        self.recognizer.self_test.return_value = True
        p = self.processor = face.FaceRealTimeProcessor.__new__(
            face.FaceRealTimeProcessor
        )
        p.recognizer = self.recognizer
        p.requires_face_detection = True
        p.face_detector = MagicMock()
        p.health_state = "starting"
        p.failed_faces = p.failed_self_tests = 0
        p.started = self.now
        p.next_heartbeat = p.next_self_test = 0.0
        p.metrics = SimpleNamespace(
            face_rec_state=SimpleNamespace(value="starting"),
            face_rec_checked=SimpleNamespace(value=0.0),
            face_rec_fps=SimpleNamespace(value=0.0),
        )

    def beat(self, seconds: float = face.HEARTBEAT_SECONDS) -> str:
        self.now += seconds
        self.processor.heartbeat()
        return self.processor.metrics.face_rec_state.value

    def test_healthy_after_the_warmup(self):
        self.assertEqual(self.beat(1), "starting")
        self.assertEqual(self.beat(face.HEALTH_WARMUP_SECONDS), "ok")
        self.assertEqual(self.processor.metrics.face_rec_checked.value, self.now + 1e9)

    def test_does_little_work(self):
        for _ in range(600):  # one minute of maintainer loops
            self.beat(0.1)
        self.assertLessEqual(self.recognizer.health.call_count, 7)
        self.assertLessEqual(self.recognizer.self_test.call_count, 2)

    def test_reports_what_is_wrong(self):
        self.beat(face.HEALTH_WARMUP_SECONDS)
        for state in ("loading", "no_model", "empty"):
            self.recognizer.health.return_value = state
            self.assertEqual(self.beat(), state)
        self.processor.face_detector = None
        self.assertEqual(self.beat(), "no_model")

    def test_broken_model_is_reported_then_restarted(self):
        self.assertEqual(self.beat(face.HEALTH_WARMUP_SECONDS), "ok")
        for failure in ({"side_effect": RuntimeError("CUDA lost")}, {}):
            self.recognizer.self_test = MagicMock(return_value=False, **failure)
            self.processor.failed_self_tests = 0
            self.assertEqual(self.beat(face.SELF_TEST_SECONDS), "failing")
            self.assertEqual(self.beat(), "failing")  # until the next self-test
            with self.assertRaises(RuntimeError):
                self.beat(face.SELF_TEST_SECONDS)
            self.assertEqual(self.processor.metrics.face_rec_state.value, "failing")

    def test_recovers(self):
        self.beat(face.HEALTH_WARMUP_SECONDS)
        self.recognizer.self_test.return_value = False
        self.assertEqual(self.beat(face.SELF_TEST_SECONDS), "failing")
        self.recognizer.self_test.return_value = True
        self.assertEqual(self.beat(face.SELF_TEST_SECONDS), "ok")

    def test_faces_that_cannot_be_processed(self):
        """They are counted, and none of them ends the process."""
        self.beat(face.HEALTH_WARMUP_SECONDS)
        p = self.processor
        p.requires_face_detection = False
        p.faces_per_second = MagicMock()
        p.inference_speed = MagicMock()
        p.unauthorized = MagicMock()
        p.person_face_history = {}
        p.config = MagicMock()
        p.config.cameras["door"].face_recognition.min_area = 1
        person = {
            "camera": "door",
            "id": "1",
            "label": "person",
            "current_attributes": [{"label": "face", "score": 1, "box": (0, 0, 8, 8)}],
        }
        frame = np.zeros((24, 16), np.uint8)
        self.recognizer.classify.side_effect = RuntimeError("CUDA lost")
        for _ in range(face.MAX_FAILED_FACES):
            self.assertEqual(self.beat(), "ok")
            p.process_frame(person, frame)
        self.assertEqual(self.beat(), "failing")

        self.recognizer.classify.side_effect = None
        self.recognizer.classify.return_value = None
        p.process_frame(person, frame)
        self.assertEqual(self.beat(), "ok")


class TestMaintainer(unittest.TestCase):
    def test_does_not_wait_for_a_camera(self):
        """With every camera offline, the loop must still reach the heartbeat."""
        maintainer = EmbeddingMaintainer.__new__(EmbeddingMaintainer)
        maintainer.detection_subscriber = DetectionSubscriber("video")
        self.addCleanup(maintainer.detection_subscriber.stop)
        loop = threading.Thread(target=maintainer._process_frame_updates, daemon=True)
        loop.start()
        loop.join(5)
        self.assertFalse(loop.is_alive())


class TestStats(unittest.TestCase):
    def test_silence_means_stopped(self):
        def state(value, checked, now):
            metrics = SimpleNamespace(
                face_rec_state=SimpleNamespace(value=value),
                face_rec_checked=SimpleNamespace(value=checked),
            )
            return face_recognition_state(metrics, now)

        self.assertEqual(state("starting", 0.0, 5000.0), "starting")
        self.assertEqual(state("ok", 5000.0, 5000.0 + 60), "ok")
        self.assertEqual(state("ok", 5000.0, 4000.0), "ok")  # clock set back
        late = 5000.0 + FACE_RECOGNITION_TIMEOUT + 1
        self.assertEqual(state("ok", 5000.0, late), "stopped")


if __name__ == "__main__":
    unittest.main()
