"""Black Star: selectable face models, their licence notes and loading."""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from pydantic import ValidationError

# isort: off
# Load the embeddings package first, the same order the app imports it in.
import frigate.embeddings  # noqa: F401

# isort: on
from frigate.config.classification import FaceModelEnum, FaceRecognitionConfig
from frigate.data_processing.common.face import model as face_model
from frigate.data_processing.common.face.catalog import (
    FACE_MODELS,
    CommercialUse,
    licence_summary,
)
from frigate.embeddings.onnx import face_embedding
from frigate.types import ModelStatusTypesEnum


class TestFaceModelConfig(unittest.TestCase):
    def test_default_follows_model_size(self):
        self.assertEqual(
            FaceRecognitionConfig().resolved_model(), FaceModelEnum.facenet
        )
        self.assertEqual(
            FaceRecognitionConfig(model_size="large").resolved_model(),
            FaceModelEnum.arcface,
        )

    def test_model_overrides_model_size(self):
        cfg = FaceRecognitionConfig(model_size="large", model="auraface")
        self.assertEqual(cfg.resolved_model(), FaceModelEnum.auraface)

    def test_custom_needs_a_path(self):
        with self.assertRaises(ValidationError):
            FaceRecognitionConfig(model="custom")

        cfg = FaceRecognitionConfig(model="custom", custom_model_path="/config/m.onnx")
        self.assertEqual(cfg.resolved_model(), FaceModelEnum.custom)


class TestCatalog(unittest.TestCase):
    def test_every_model_has_licence_notes(self):
        self.assertEqual(set(FACE_MODELS), set(FaceModelEnum))

        for info in FACE_MODELS.values():
            self.assertTrue(info.licence and info.restrictions and info.accuracy)

    def test_licence_status(self):
        self.assertEqual(
            FACE_MODELS[FaceModelEnum.arcface].commercial_use,
            CommercialUse.not_allowed,
        )
        self.assertEqual(
            FACE_MODELS[FaceModelEnum.auraface].commercial_use, CommercialUse.allowed
        )
        self.assertIn("non-commercial", licence_summary(FaceModelEnum.arcface))


def _fake_runner(input_name: str) -> MagicMock:
    runner = MagicMock()
    runner.get_input_names.return_value = [input_name]
    return runner


class TestPreprocessing(unittest.TestCase):
    def _embedder(self, cls, input_name):
        emb = cls.__new__(cls)
        emb.runner = _fake_runner(input_name)
        return emb

    def test_arcface_style_scales_to_minus_one_one(self):
        emb = self._embedder(face_embedding.AuraFaceEmbedding, "input.1")
        img = np.zeros((112, 112, 3), dtype=np.uint8)
        img[:, :, 2] = 255  # BGR red

        out = emb._preprocess_inputs([img])[0]

        self.assertEqual(list(out), ["input.1"])
        frame = out["input.1"]
        self.assertEqual(frame.shape, (1, 3, 112, 112))
        self.assertAlmostEqual(float(frame[0, 0].mean()), 1.0)  # R channel first
        self.assertAlmostEqual(float(frame[0, 2].mean()), -1.0)

    def test_sface_feeds_raw_rgb(self):
        emb = self._embedder(face_embedding.SFaceEmbedding, "data")
        img = np.zeros((112, 112, 3), dtype=np.uint8)
        img[:, :, 2] = 200  # BGR red

        frame = emb._preprocess_inputs([img])[0]["data"]

        self.assertAlmostEqual(float(frame[0, 0].mean()), 200.0)
        self.assertAlmostEqual(float(frame[0, 2].mean()), 0.0)


class TestDownloadChecksum(unittest.TestCase):
    def _embedder(self, sha256):
        emb = face_embedding.OnnxFaceEmbedding.__new__(face_embedding.OnnxFaceEmbedding)
        emb.model_name = "facedet"
        emb.download_urls = {"m.onnx": "https://example.invalid/m.onnx"}
        emb.sha256 = sha256
        emb.downloader = MagicMock()
        return emb

    def _download(self, emb, path):
        def fake_download(url, save_path):
            with open(save_path, "wb") as f:
                f.write(b"model bytes")

        with patch.object(
            face_embedding.ModelDownloader,
            "download_from_url",
            side_effect=fake_download,
        ):
            emb._download_model(path)

        return emb.downloader.requestor.send_data.call_args[0][1]["state"]

    def test_mismatch_deletes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.onnx")
            state = self._download(self._embedder("0" * 64), path)

            self.assertEqual(state, ModelStatusTypesEnum.error)
            self.assertFalse(os.path.exists(path))

    def test_match_keeps_file(self):
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.onnx")
            good = hashlib.sha256(b"model bytes").hexdigest()
            state = self._download(self._embedder(good), path)

            self.assertEqual(state, ModelStatusTypesEnum.downloaded)
            self.assertTrue(os.path.exists(path))


class TestRecognizerSelection(unittest.TestCase):
    def _config(self, **face):
        config = MagicMock()
        config.face_recognition = FaceRecognitionConfig(**face)
        return config

    @patch.object(face_model.FaceRecognizer, "init_landmark_detector")
    def test_factory_picks_model(self, _landmarks):
        cases = {
            "facenet": (face_model.FaceNetRecognizer, "FaceNetEmbedding"),
            "arcface": (face_model.ArcFaceRecognizer, None),
            "auraface": (face_model.AuraFaceRecognizer, None),
            "sface": (face_model.SFaceRecognizer, None),
        }

        for name, (cls, _) in cases.items():
            with (
                patch.object(face_model, "FaceNetEmbedding"),
                patch.object(cls, "embedder_class", MagicMock(), create=True),
            ):
                recognizer = face_model.create_face_recognizer(self._config(model=name))
                self.assertIsInstance(recognizer, cls, name)

    @patch.object(face_model.FaceRecognizer, "init_landmark_detector")
    def test_missing_custom_model_disables_matching(self, _landmarks):
        config = self._config(model="custom", custom_model_path="/nonexistent/x.onnx")

        with self.assertLogs(face_model.logger, level="ERROR"):
            recognizer = face_model.create_face_recognizer(config)

        self.assertIsInstance(recognizer, face_model.CustomFaceRecognizer)
        self.assertIsNone(recognizer.face_embedder)
        recognizer.landmark_detector = MagicMock()
        self.assertIsNone(recognizer.classify(np.zeros((64, 64, 3), np.uint8)))
        self.assertIsNone(recognizer.embed(np.zeros((64, 64, 3), np.uint8)))

    def test_models_use_their_own_calibration(self):
        # AuraFace and SFace score all pairs higher than ArcFace; ArcFace's
        # centre would let strangers reach high confidence with them.
        arcface = face_model.ArcFaceRecognizer.similarity_median
        self.assertGreaterEqual(face_model.AuraFaceRecognizer.similarity_median, 0.55)
        self.assertGreaterEqual(face_model.SFaceRecognizer.similarity_median, 0.55)
        self.assertLess(arcface, 0.4)


if __name__ == "__main__":
    unittest.main()
