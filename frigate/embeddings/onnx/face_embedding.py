"""Facenet Embeddings."""

import hashlib
import logging
import os

import numpy as np

from frigate.const import MODEL_CACHE_DIR, UPDATE_MODEL_STATE
from frigate.detectors.detection_runners import get_optimized_runner
from frigate.embeddings.types import EnrichmentModelTypeEnum
from frigate.log import suppress_stderr_during
from frigate.types import ModelStatusTypesEnum
from frigate.util.downloader import ModelDownloader

from ...config import FaceRecognitionConfig
from .base_embedding import BaseEmbedding

try:
    from tflite_runtime.interpreter import Interpreter
except ModuleNotFoundError:
    from ai_edge_litert.interpreter import Interpreter

logger = logging.getLogger(__name__)

ARCFACE_INPUT_SIZE = 112
FACENET_INPUT_SIZE = 160

# Black Star: pinned Hugging Face revisions and the files' published SHA-256
AURAFACE_REVISION = "af6d057c9b0ec4071d4c49c80e3539258798b609"
AURAFACE_SHA256 = "a7933ea5330113b01c9b60351d8f4c33003f145d8470ac5f0e52ee2effe25c60"
SFACE_REVISION = "3d7082438a6e4551e840c9b2bb60b71e8da4b524"
SFACE_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"


class FaceNetEmbedding(BaseEmbedding):
    def __init__(self):
        GITHUB_ENDPOINT = os.environ.get("GITHUB_ENDPOINT", "https://github.com")
        super().__init__(
            model_name="facedet",
            model_file="facenet.tflite",
            download_urls={
                "facenet.tflite": f"{GITHUB_ENDPOINT}/NickM-27/facenet-onnx/releases/download/v1.0/facenet.tflite",
            },
        )
        self.download_path = os.path.join(MODEL_CACHE_DIR, self.model_name)
        self.tokenizer = None
        self.feature_extractor = None
        self.runner = None
        files_names = list(self.download_urls.keys())

        if not all(
            os.path.exists(os.path.join(self.download_path, n)) for n in files_names
        ):
            logger.debug(f"starting model download for {self.model_name}")
            self.downloader = ModelDownloader(
                model_name=self.model_name,
                download_path=self.download_path,
                file_names=files_names,
                download_func=self._download_model,
            )
            self.downloader.ensure_model_files()
        else:
            self.downloader = None
            self._load_model_and_utils()
            logger.debug(f"models are already downloaded for {self.model_name}")

    def _load_model_and_utils(self):
        if self.runner is None:
            if self.downloader:
                self.downloader.wait_for_download()

            # Suppress TFLite delegate creation messages that bypass Python logging
            with suppress_stderr_during("tflite_interpreter_init"):
                self.runner = Interpreter(
                    model_path=os.path.join(MODEL_CACHE_DIR, "facedet/facenet.tflite"),
                    num_threads=2,
                )
                self.runner.allocate_tensors()
            self.tensor_input_details = self.runner.get_input_details()
            self.tensor_output_details = self.runner.get_output_details()

    def _preprocess_inputs(self, raw_inputs):
        pil = self._process_image(self._bgr_to_rgb(raw_inputs[0]))

        # handle images larger than input size
        width, height = pil.size
        if width != FACENET_INPUT_SIZE or height != FACENET_INPUT_SIZE:
            if width > height:
                new_height = int(((height / width) * FACENET_INPUT_SIZE) // 4 * 4)
                pil = pil.resize((FACENET_INPUT_SIZE, new_height))
            else:
                new_width = int(((width / height) * FACENET_INPUT_SIZE) // 4 * 4)
                pil = pil.resize((new_width, FACENET_INPUT_SIZE))

        og = np.array(pil).astype(np.float32)

        # Image must be FACE_EMBEDDING_SIZExFACE_EMBEDDING_SIZE
        og_h, og_w, channels = og.shape
        frame = np.zeros(
            (FACENET_INPUT_SIZE, FACENET_INPUT_SIZE, channels), dtype=np.float32
        )

        # compute center offset
        x_center = (FACENET_INPUT_SIZE - og_w) // 2
        y_center = (FACENET_INPUT_SIZE - og_h) // 2

        # copy img image into center of result image
        frame[y_center : y_center + og_h, x_center : x_center + og_w] = og

        # run facenet normalization
        frame = (frame / 127.5) - 1.0

        frame = np.expand_dims(frame, axis=0)
        return frame

    def __call__(self, inputs):
        self._load_model_and_utils()
        processed = self._preprocess_inputs(inputs)
        self.runner.set_tensor(self.tensor_input_details[0]["index"], processed)
        self.runner.invoke()
        return self.runner.get_tensor(self.tensor_output_details[0]["index"])


class OnnxFaceEmbedding(BaseEmbedding):
    """Black Star: 112x112 ONNX face embedder shared by ArcFace, AuraFace, SFace
    and operator-supplied models.

    ``normalize`` selects the input scaling: True maps pixels to [-1, 1]
    (InsightFace/ArcFace style), False feeds raw 0-255 values (OpenCV SFace).
    """

    normalize: bool = True
    model_type: str = EnrichmentModelTypeEnum.arcface.value

    def __init__(
        self,
        config: FaceRecognitionConfig,
        model_file: str,
        download_url: str | None = None,
        sha256: str | None = None,
        model_path: str | None = None,
    ):
        super().__init__(
            model_name="facedet",
            model_file=model_file,
            download_urls={model_file: download_url} if download_url else {},
        )
        self.config = config
        self.sha256 = sha256
        self.download_path = os.path.join(MODEL_CACHE_DIR, self.model_name)
        self.model_path = model_path or os.path.join(self.download_path, model_file)
        self.tokenizer = None
        self.feature_extractor = None
        self.runner = None

        if os.path.exists(self.model_path):
            self.downloader = None
            self._load_model_and_utils()
            logger.debug(f"model already present for {self.model_file}")
        elif download_url:
            logger.debug(f"starting model download for {self.model_file}")
            self.downloader = ModelDownloader(
                model_name=self.model_name,
                download_path=self.download_path,
                file_names=[model_file],
                download_func=self._download_model,
            )
            self.downloader.ensure_model_files()
        else:
            raise FileNotFoundError(f"face model file not found: {self.model_path}")

    def _download_model(self, path: str):
        """Download, then check the file against its published SHA-256."""
        file_name = os.path.basename(path)
        state = ModelStatusTypesEnum.downloaded

        try:
            ModelDownloader.download_from_url(self.download_urls[file_name], path)

            if self.sha256 and file_sha256(path) != self.sha256:
                os.remove(path)
                raise ValueError(
                    f"{file_name} does not match its published checksum and was deleted"
                )
        except Exception as e:
            logger.error(f"Face model download failed: {e}")
            state = ModelStatusTypesEnum.error

        self.downloader.requestor.send_data(
            UPDATE_MODEL_STATE,
            {"model": f"{self.model_name}-{file_name}", "state": state},
        )

    def _load_model_and_utils(self):
        if self.runner is None:
            if self.downloader:
                self.downloader.wait_for_download()

            self.runner = get_optimized_runner(
                self.model_path,
                device=self.config.device or "GPU",
                model_type=self.model_type,
            )

    def _preprocess_inputs(self, raw_inputs):
        pil = self._process_image(self._bgr_to_rgb(raw_inputs[0]))

        # handle images larger than input size
        width, height = pil.size
        if width != ARCFACE_INPUT_SIZE or height != ARCFACE_INPUT_SIZE:
            if width > height:
                new_height = int(((height / width) * ARCFACE_INPUT_SIZE) // 4 * 4)
                pil = pil.resize((ARCFACE_INPUT_SIZE, new_height))
            else:
                new_width = int(((width / height) * ARCFACE_INPUT_SIZE) // 4 * 4)
                pil = pil.resize((new_width, ARCFACE_INPUT_SIZE))

        og = np.array(pil).astype(np.float32)

        # Image must be FACE_EMBEDDING_SIZExFACE_EMBEDDING_SIZE
        og_h, og_w, channels = og.shape
        frame = np.zeros(
            (ARCFACE_INPUT_SIZE, ARCFACE_INPUT_SIZE, channels), dtype=np.float32
        )

        # compute center offset
        x_center = (ARCFACE_INPUT_SIZE - og_w) // 2
        y_center = (ARCFACE_INPUT_SIZE - og_h) // 2

        # copy img image into center of result image
        frame[y_center : y_center + og_h, x_center : x_center + og_w] = og

        if self.normalize:
            # arcface normalization
            frame = (frame / 127.5) - 1.0

        frame = np.transpose(frame, (2, 0, 1))
        frame = np.expand_dims(frame, axis=0)
        return [{self.runner.get_input_names()[0]: frame}]


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()

    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)

    return digest.hexdigest()


class ArcfaceEmbedding(OnnxFaceEmbedding):
    """InsightFace glintr100. Weights are non-commercial research only."""

    def __init__(self, config: FaceRecognitionConfig):
        GITHUB_ENDPOINT = os.environ.get("GITHUB_ENDPOINT", "https://github.com")
        super().__init__(
            config,
            model_file="arcface.onnx",
            download_url=f"{GITHUB_ENDPOINT}/NickM-27/facenet-onnx/releases/download/v1.0/arcface.onnx",
        )


class AuraFaceEmbedding(OnnxFaceEmbedding):
    """Black Star: fal AuraFace v1 (ResNet100, Apache 2.0)."""

    model_type = EnrichmentModelTypeEnum.auraface.value

    def __init__(self, config: FaceRecognitionConfig):
        HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://huggingface.co")
        super().__init__(
            config,
            model_file="auraface.onnx",
            download_url=f"{HF_ENDPOINT}/fal/AuraFace-v1/resolve/{AURAFACE_REVISION}/glintr100.onnx",
            sha256=AURAFACE_SHA256,
        )


class SFaceEmbedding(OnnxFaceEmbedding):
    """Black Star: OpenCV Zoo SFace (MobileFaceNet, Apache 2.0)."""

    normalize = False
    model_type = EnrichmentModelTypeEnum.sface.value

    def __init__(self, config: FaceRecognitionConfig):
        HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://huggingface.co")
        super().__init__(
            config,
            model_file="sface.onnx",
            download_url=f"{HF_ENDPOINT}/opencv/face_recognition_sface/resolve/{SFACE_REVISION}/face_recognition_sface_2021dec.onnx",
            sha256=SFACE_SHA256,
        )


class CustomFaceEmbedding(OnnxFaceEmbedding):
    """Black Star: operator-supplied ONNX model at custom_model_path."""

    model_type = EnrichmentModelTypeEnum.custom_face.value

    def __init__(self, config: FaceRecognitionConfig):
        path = config.custom_model_path or ""
        super().__init__(
            config,
            model_file=os.path.basename(path) or "custom.onnx",
            model_path=path,
        )
