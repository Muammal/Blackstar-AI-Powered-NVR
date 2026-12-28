"""Black Star: loading the Face Library must survive failures."""

import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

# isort: off
# Load the embeddings package first, the same order the app imports it in.
import frigate.embeddings  # noqa: F401

# isort: on
from frigate.data_processing.common.face import model as face_model


class TestFaceLibraryBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ("Amal", "Basim", "train"):
            os.makedirs(os.path.join(tmp.name, name))
            cv2.imwrite(
                os.path.join(tmp.name, name, "1.png"), np.zeros((8, 8, 3), np.uint8)
            )
        for target, value in (("FACE_DIR", tmp.name), ("BUILD_RETRY_SECONDS", 0.3)):
            patcher = patch.object(face_model, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.embedder = MagicMock(return_value=[np.ones(4, np.float32)])

    def recognizer(self, cls):
        rec = cls.__new__(cls)
        rec.config = MagicMock()
        rec.config.face_recognition.blur_confidence_filter = False
        rec.landmark_detector = MagicMock()
        rec.align_face = lambda image, w, h: image
        rec.mean_embs = {}
        rec.model_builder_queue = None
        rec.face_embedder = self.embedder
        return rec

    def classify_until(self, rec, seconds=5.0):
        end = time.monotonic() + seconds
        result = None
        while result is None and time.monotonic() < end:
            result = rec.classify(np.zeros((8, 8, 3), np.uint8))
            time.sleep(0.01)
        return result

    def test_builds_everyone_except_the_train_folder(self):
        for cls in (face_model.AuraFaceRecognizer, face_model.FaceNetRecognizer):
            rec = self.recognizer(cls)
            self.assertIsNotNone(self.classify_until(rec))
            self.assertEqual(set(rec.mean_embs), {"Amal", "Basim"})

    def test_recovers_after_a_failed_build(self):
        for cls in (face_model.AuraFaceRecognizer, face_model.FaceNetRecognizer):
            self.embedder.side_effect = [RuntimeError("CUDA out of memory")] + [
                [np.ones(4, np.float32)]
            ] * 10
            rec = self.recognizer(cls)
            with self.assertLogs(face_model.logger, "ERROR") as logs:
                self.assertIsNotNone(self.classify_until(rec))
            self.assertIn("CUDA out of memory", logs.output[0])
            # nobody is missing after the retry
            self.assertEqual(set(rec.mean_embs), {"Amal", "Basim"})

    def test_waits_before_trying_again(self):
        self.embedder.side_effect = RuntimeError("CUDA out of memory")
        rec = self.recognizer(face_model.AuraFaceRecognizer)
        with (
            patch.object(face_model, "BUILD_RETRY_SECONDS", 60),
            self.assertLogs(face_model.logger, "ERROR"),
        ):
            self.assertIsNone(self.classify_until(rec, seconds=0.6))
        self.assertEqual(self.embedder.call_count, 1)

    def test_a_damaged_photo_does_not_stop_the_others(self):
        rec = self.recognizer(face_model.AuraFaceRecognizer)
        calls = []

        def align(image, w, h):
            calls.append(1)
            if len(calls) == 1:
                raise cv2.error("no landmarks")
            return image

        rec.align_face = align
        with self.assertLogs(face_model.logger, "WARNING"):
            self.assertIsNotNone(self.classify_until(rec))
        self.assertEqual(len(rec.mean_embs), 1)

    def test_a_slow_build_is_reported_once(self):
        rec = self.recognizer(face_model.AuraFaceRecognizer)
        rec.start_build(self.embedder)
        time.sleep(0.2)
        rec.model_builder_queue = face_model.queue.Queue()  # never answers
        rec.build_started -= face_model.BUILD_SLOW_SECONDS + 1
        with self.assertLogs(face_model.logger, "WARNING") as logs:
            self.assertIsNone(rec.finish_build())
            self.assertIsNone(rec.finish_build())
        self.assertEqual(len(logs.output), 1)


if __name__ == "__main__":
    unittest.main()
