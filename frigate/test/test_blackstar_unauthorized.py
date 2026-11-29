"""Black Star: unit tests for unauthorized-person logic, access periods and incidents."""

import os
import tempfile
import unittest

import numpy as np

from frigate.data_processing.common.face.access import (
    ACCESS_EXPIRED,
    ACCESS_NOT_YET_VALID,
    FaceAccessStore,
    access_status,
)
from frigate.data_processing.common.face.incidents import IncidentStore
from frigate.data_processing.common.face.unauthorized import (
    REASON_UNKNOWN,
    AlertAction,
    IncidentLinker,
    UnauthorizedTracker,
    is_unauthorized_label,
    unauthorized_label,
)

THRESHOLD = 0.9


def record(tracker, oid, name, score, now, access_reason=None, camera="cam", min_faces=3, cooldown=60):
    return tracker.record_face(
        oid,
        camera,
        name,
        score,
        now,
        access_reason=access_reason,
        recognition_threshold=THRESHOLD,
        min_unknown_faces=min_faces,
        cooldown=cooldown,
    )


class TestUnauthorizedTracker(unittest.TestCase):
    def test_unknown_after_min_faces(self):
        t = UnauthorizedTracker()
        self.assertEqual(record(t, "a", "unknown", 0.3, 0).action, AlertAction.none)
        self.assertEqual(record(t, "a", "Jane", 0.85, 1).action, AlertAction.none)
        d = record(t, "a", "unknown", 0.2, 2)
        self.assertEqual(d.action, AlertAction.alert)
        self.assertEqual(d.reason, REASON_UNKNOWN)
        self.assertTrue(t.is_flagged("a"))
        # reported only once
        self.assertEqual(record(t, "a", "unknown", 0.2, 3).action, AlertAction.none)

    def test_authorized_match_never_alerts(self):
        t = UnauthorizedTracker()
        record(t, "a", "Jane", 0.95, 0)
        for i in range(10):
            self.assertEqual(record(t, "a", "unknown", 0.1, i).action, AlertAction.none)
        self.assertFalse(t.is_flagged("a"))

    def test_later_authorized_match_clears_flag(self):
        t = UnauthorizedTracker()
        for i in range(3):
            record(t, "a", "unknown", 0.1, i)
        self.assertTrue(t.is_flagged("a"))
        record(t, "a", "Jane", 0.95, 4)
        self.assertFalse(t.is_flagged("a"))

    def test_expired_access_alerts_immediately_with_name(self):
        t = UnauthorizedTracker()
        d = record(t, "a", "Jane", 0.95, 0, access_reason=ACCESS_EXPIRED)
        self.assertEqual(d.action, AlertAction.alert)
        self.assertEqual((d.reason, d.name), (ACCESS_EXPIRED, "Jane"))

    def test_low_confidence_match_with_expired_access_counts_as_unknown(self):
        t = UnauthorizedTracker()
        # access reason is ignored when the match is not confident
        d = record(t, "a", "Jane", 0.85, 0, access_reason=ACCESS_EXPIRED, min_faces=1)
        self.assertEqual(d.reason, REASON_UNKNOWN)

    def test_cooldown_per_camera(self):
        t = UnauthorizedTracker()
        self.assertEqual(record(t, "a", "unknown", 0.1, 0, min_faces=1).action, AlertAction.alert)
        self.assertEqual(record(t, "b", "unknown", 0.1, 30, min_faces=1).action, AlertAction.suppressed)
        self.assertTrue(t.is_flagged("b"))  # still labelled and tracked
        self.assertEqual(
            record(t, "c", "unknown", 0.1, 30, camera="other", min_faces=1).action,
            AlertAction.alert,
        )
        self.assertEqual(record(t, "d", "unknown", 0.1, 61, min_faces=1).action, AlertAction.alert)

    def test_snapshot_interval(self):
        t = UnauthorizedTracker()
        self.assertFalse(t.snapshot_due("a", 0, 10))  # not flagged
        record(t, "a", "unknown", 0.1, 0, min_faces=1)
        self.assertTrue(t.snapshot_due("a", 0, 10))
        self.assertFalse(t.snapshot_due("a", 9.9, 10))
        self.assertTrue(t.snapshot_due("a", 10, 10))
        self.assertFalse(t.snapshot_due("a", 100, 0))  # disabled
        t.forget("a")
        self.assertFalse(t.snapshot_due("a", 200, 10))


class TestLabels(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(unauthorized_label(REASON_UNKNOWN, None, "Unauthorized"), "Unauthorized")
        self.assertEqual(unauthorized_label(ACCESS_EXPIRED, "Jane", "X"), "Jane (access expired)")
        self.assertEqual(unauthorized_label(ACCESS_NOT_YET_VALID, "Jane", "X"), "Jane (not yet valid)")
        self.assertTrue(is_unauthorized_label("Unauthorized", "Unauthorized"))
        self.assertTrue(is_unauthorized_label("Jane (access expired)", "Unauthorized"))
        self.assertFalse(is_unauthorized_label("Jane", "Unauthorized"))
        self.assertFalse(is_unauthorized_label(None, "Unauthorized"))


class TestPose(unittest.TestCase):
    def test_pose_from_landmarks(self):
        from frigate.data_processing.common.face.pose import pose_from_landmarks

        # right eye, left eye, nose, right mouth, left mouth
        frontal = np.array([[40, 50], [80, 50], [60, 70], [45, 85], [75, 85]], float)
        yaw, pitch = pose_from_landmarks(frontal)
        self.assertAlmostEqual(yaw, 0.0)
        self.assertAlmostEqual(pitch, 20 / 35)

        turned = frontal.copy()
        turned[2, 0] = 76  # nose shifted sideways by 0.4 eye distances
        self.assertAlmostEqual(pose_from_landmarks(turned)[0], 0.4)

        down = frontal.copy()
        down[2, 1] = 80  # nose closer to the mouth line
        self.assertGreater(pose_from_landmarks(down)[1], pitch)


class TestIncidentLinker(unittest.TestCase):
    @staticmethod
    def sim(a, b):
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))

    def test_links_similar_faces_within_window(self):
        linker = IncidentLinker()
        face = np.array([1.0, 0.0, 0.0])
        first, new1 = linker.assign(0, window=600, embedding=face, similarity=self.sim, threshold=0.8)
        same, new2 = linker.assign(100, window=600, embedding=np.array([0.95, 0.1, 0.0]), similarity=self.sim, threshold=0.8)
        other, new3 = linker.assign(120, window=600, embedding=np.array([0.0, 1.0, 0.0]), similarity=self.sim, threshold=0.8)
        self.assertTrue(new1)
        self.assertEqual((same, new2), (first, False))
        self.assertNotEqual(other, first)
        self.assertTrue(new3)

    def test_window_expiry_and_names(self):
        linker = IncidentLinker()
        a, _ = linker.assign(0, window=60, name="Jane")
        b, new = linker.assign(30, window=60, name="Jane")
        self.assertEqual((a, new), (b, False))
        c, new = linker.assign(200, window=60, name="Jane")
        self.assertNotEqual(c, a)
        self.assertTrue(new)

    def test_without_embedding_creates_new(self):
        linker = IncidentLinker()
        a, _ = linker.assign(0, window=600)
        b, new = linker.assign(1, window=600)
        self.assertNotEqual(a, b)
        self.assertTrue(new)


class TestAccess(unittest.TestCase):
    def test_access_status(self):
        self.assertIsNone(access_status(None, 100))
        window = {"valid_from": 100, "valid_until": 200}
        self.assertEqual(access_status(window, 50), ACCESS_NOT_YET_VALID)
        self.assertIsNone(access_status(window, 150))
        self.assertEqual(access_status(window, 200), ACCESS_EXPIRED)
        self.assertIsNone(access_status({"valid_from": None, "valid_until": 300}, 10))

    def test_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "face_access.json")
            store = FaceAccessStore(path)
            store.set("Jane", 100, 200)
            reader = FaceAccessStore(path)  # separate process view
            self.assertEqual(reader.status("Jane", 250), ACCESS_EXPIRED)
            store.rename("Jane", "Jane D")
            self.assertIsNone(reader.get("Jane"))
            self.assertEqual(reader.get("Jane D"), {"valid_from": 100, "valid_until": 200})
            store.set("Jane D", None, None)  # permanent
            self.assertIsNone(reader.status("Jane D", 10**10))


class TestIncidentStore(unittest.TestCase):
    def test_record_list_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            store = IncidentStore(d)
            # images are saved before the incident record exists
            face_path = store.image_path("100-abc", "face-e1.webp")
            self.assertTrue(os.path.isdir(os.path.dirname(face_path)))
            open(face_path, "wb").close()
            store.record_detection("100-abc", is_new=True, now=100, camera="door", event_id="e1", reason="unknown", name=None, face_file="face-e1.webp")
            store.add_sighting("100-abc", now=110, camera="hall", event_id="e1", file_name="110.000-hall.jpg")
            store.record_detection("100-abc", is_new=False, now=200, camera="lab", event_id="e2", reason="unknown", name=None, face_file="face-e2.webp")
            incident = store.get("100-abc")
            self.assertEqual(incident["cameras"], ["door", "hall", "lab"])
            self.assertEqual(incident["events"], ["e1", "e2"])
            self.assertEqual(incident["face"], "face-e1.webp")
            # a missing recorded crop falls back to another saved crop
            os.remove(face_path)
            open(store.image_path("100-abc", "face-e2.webp"), "wb").close()
            self.assertEqual(store.get("100-abc")["face"], "face-e2.webp")
            self.assertEqual(len(incident["sightings"]), 1)
            self.assertEqual(incident["last_seen"], 200)
            self.assertEqual(len(store.list()), 1)
            self.assertIsNone(store.get("../etc"))
            self.assertEqual(store.cleanup(retain_days=1, now=200 + 2 * 86400), 1)
            self.assertEqual(store.list(), [])


if __name__ == "__main__":
    unittest.main()
