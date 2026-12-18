"""Tests for the Black Star liveness (photo / screen) check."""

import unittest

import numpy as np

from frigate.config.classification import (
    FaceRecognitionConfig,
    LivenessModeEnum,
)
from frigate.data_processing.common.face.liveness import (
    LivenessModel,
    LivenessTracker,
    Verdict,
    context_box,
)
from frigate.data_processing.common.face.ntfy import alert_text
from frigate.data_processing.common.face.unauthorized import (
    REASON_SPOOF,
    AlertAction,
    UnauthorizedTracker,
    is_unauthorized_label,
    unauthorized_label,
)


def record(tracker, name, score, now, access_reason=None):
    return tracker.record_face(
        "a",
        "door",
        name,
        score,
        now,
        access_reason=access_reason,
        recognition_threshold=0.8,
        min_unknown_faces=3,
        cooldown=0,
    )


class TestContextBox(unittest.TestCase):
    def test_grows_around_centre(self):
        # 100x100 face centred in a large frame, x2.7 -> 270 px
        self.assertEqual(
            context_box(1920, 1080, (910, 490, 1010, 590), 2.7), (825, 405, 1095, 675)
        )

    def test_shifted_inside_the_frame(self):
        x1, y1, x2, y2 = context_box(1280, 720, (0, 0, 100, 100), 4.0)
        self.assertEqual((x1, y1), (0, 0))
        self.assertEqual((x2 - x1, y2 - y1), (400, 400))
        x1, y1, x2, y2 = context_box(1280, 720, (1180, 620, 1280, 720), 4.0)
        self.assertLessEqual(x2, 1279)
        self.assertLessEqual(y2, 719)
        self.assertEqual((x2 - x1, y2 - y1), (400, 400))

    def test_scale_limited_by_small_frame(self):
        x1, y1, x2, y2 = context_box(300, 200, (100, 50, 200, 150), 4.0)
        self.assertGreaterEqual(x1, 0)
        self.assertGreaterEqual(y1, 0)
        self.assertLessEqual(y2, 199)


class TestLivenessModel(unittest.TestCase):
    def test_runs_on_a_frame(self):
        model = LivenessModel()
        rng = np.random.default_rng(1)
        frame = rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8)
        score = model.score(frame, (600, 300, 700, 420))
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)

    def test_empty_crop_is_never_a_spoof(self):
        model = LivenessModel()
        self.assertEqual(model.score(np.zeros((0, 0, 3), np.uint8), (0, 0, 1, 1)), 1.0)


class TestLivenessTracker(unittest.TestCase):
    def test_decides_after_min_frames(self):
        t = LivenessTracker(threshold=0.5, min_frames=3)
        self.assertEqual(t.add("a", 0.1), Verdict.undecided)
        self.assertEqual(t.add("a", 0.2), Verdict.undecided)
        self.assertEqual(t.add("a", 0.3), Verdict.spoof)
        self.assertAlmostEqual(t.mean("a"), 0.2)

        self.assertEqual(t.add("b", 0.9), Verdict.undecided)
        t.add("b", 0.8)
        self.assertEqual(t.add("b", 0.4), Verdict.live)  # mean 0.7

    def test_average_uses_latest_ten(self):
        t = LivenessTracker(threshold=0.5, min_frames=1)
        for _ in range(10):
            t.add("a", 0.0)
        for _ in range(10):
            t.add("a", 1.0)
        self.assertEqual(t.verdict("a"), Verdict.live)

    def test_forget(self):
        t = LivenessTracker(threshold=0.5, min_frames=1)
        t.add("a", 0.0)
        t.forget("a")
        self.assertEqual(t.verdict("a"), Verdict.undecided)
        self.assertIsNone(t.mean("a"))


class TestSpoofAlerts(unittest.TestCase):
    def test_spoof_alerts_even_after_recognition(self):
        t = UnauthorizedTracker()
        # first shown as Jane (warn mode: name shown while undecided)
        self.assertEqual(record(t, "Jane", 0.95, 0).action, AlertAction.none)
        # the liveness verdict arrives later
        d = record(t, "Jane", 0.95, 1, access_reason=REASON_SPOOF)
        self.assertEqual(d.action, AlertAction.alert)
        self.assertEqual(d.reason, REASON_SPOOF)
        self.assertEqual(d.name, "Jane")
        # reported once
        self.assertEqual(
            record(t, "Jane", 0.95, 2, access_reason=REASON_SPOOF).action,
            AlertAction.none,
        )

    def test_low_confidence_spoof_is_not_a_named_alert(self):
        t = UnauthorizedTracker()
        d = record(t, "Jane", 0.5, 0, access_reason=REASON_SPOOF)
        self.assertEqual(d.action, AlertAction.none)

    def test_label_and_text(self):
        label = unauthorized_label(REASON_SPOOF, "Jane", "Unauthorized")
        self.assertEqual(label, "Jane (possible photo or screen)")
        self.assertTrue(is_unauthorized_label(label, "Unauthorized"))
        title, message = alert_text(
            {"reason": "spoof", "name": "Jane", "timestamp": 0}, "Front door"
        )
        self.assertEqual(title, "Possible photo or screen: Jane at Front door")
        self.assertIn("screen", message)


class TestConfig(unittest.TestCase):
    def test_defaults_and_values(self):
        cfg = FaceRecognitionConfig()
        self.assertEqual(cfg.liveness.mode, LivenessModeEnum.off)
        cfg = FaceRecognitionConfig(liveness={"mode": "warn", "threshold": 0.3})
        self.assertEqual(cfg.liveness.mode, LivenessModeEnum.warn)
        self.assertEqual(cfg.liveness.threshold, 0.3)
        with self.assertRaises(ValueError):
            FaceRecognitionConfig(liveness={"mode": "sometimes"})


if __name__ == "__main__":
    unittest.main()
