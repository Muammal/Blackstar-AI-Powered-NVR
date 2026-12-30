import logging
import os
import queue
import threading
import time
from abc import ABC, abstractmethod
from typing import Any

import cv2
import numpy as np
from scipy import stats

from frigate.config import FrigateConfig
from frigate.config.classification import FaceModelEnum
from frigate.const import FACE_DIR, MODEL_CACHE_DIR
from frigate.embeddings.onnx.face_embedding import (
    ArcfaceEmbedding,
    AuraFaceEmbedding,
    CustomFaceEmbedding,
    FaceNetEmbedding,
    OnnxFaceEmbedding,
    SFaceEmbedding,
)
from frigate.log import redirect_output_to_logger

logger = logging.getLogger(__name__)

BUILD_RETRY_SECONDS = 30
BUILD_SLOW_SECONDS = 60


class FaceRecognizer(ABC):
    """Face recognition runner."""

    def __init__(self, config: FrigateConfig) -> None:
        self.config = config
        self.landmark_detector: cv2.face.Facemark | None = None
        self.init_landmark_detector()

    @abstractmethod
    def build(self) -> None:
        """Build face recognition model."""
        pass

    @abstractmethod
    def clear(self) -> None:
        """Clear current built model."""
        pass

    @abstractmethod
    def classify(self, face_image: np.ndarray) -> tuple[str, float] | None:
        pass

    # Black Star: cosine-similarity median used to calibrate face-to-face
    # confidence; matches the value each model uses in classify().
    similarity_median: float = 0.3

    def embed(self, face_image: np.ndarray) -> np.ndarray | None:
        """Black Star: return the face embedding for one face crop, or None."""
        embedder = getattr(self, "face_embedder", None)

        if not self.landmark_detector or embedder is None:
            return None

        img = self.align_face(face_image, face_image.shape[1], face_image.shape[0])
        embedding: np.ndarray = embedder([img])[0].squeeze()
        return embedding

    def face_similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """Black Star: confidence (0-1) that two embeddings are the same person."""
        cosine = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
        return float(similarity_to_confidence(cosine, median=self.similarity_median))

    # Black Star: the Face Library is embedded on a background thread. If that
    # fails (GPU out of memory, damaged photo) recognition must not stay off
    # until the next restart, so a failed build is logged and tried again.
    build_retry_after: float = 0.0
    build_started: float = 0.0
    build_slow_logged: bool = False
    # photos were added or removed while a build was running
    library_changed: bool = False

    def start_build(self, embedder: Any) -> None:
        """Embed every enrolled photo in the background."""
        if time.monotonic() < self.build_retry_after:
            return

        # the thread keeps its own reference to the queue it reports to
        result: queue.Queue = queue.Queue()
        self.model_builder_queue: queue.Queue | None = result
        self.build_started = time.monotonic()
        self.build_slow_logged = False
        self.library_changed = False

        def build_model() -> None:
            try:
                result.put(self.embed_library(embedder))
            except Exception as e:
                result.put(e)

        threading.Thread(target=build_model, daemon=True).start()

    def embed_library(self, embedder: Any) -> dict[str, list[np.ndarray]]:
        embeddings: dict[str, list[np.ndarray]] = {}

        for name in os.listdir(FACE_DIR):
            face_folder = os.path.join(FACE_DIR, name)

            if name == "train" or not os.path.isdir(face_folder):
                continue

            embeddings[name] = []
            for image in os.listdir(face_folder):
                img = cv2.imread(os.path.join(face_folder, image))

                if img is None:
                    continue  # type: ignore[unreachable]

                try:
                    img = self.align_face(img, img.shape[1], img.shape[0])
                except Exception as e:  # one bad photo must not stop the rest
                    logger.warning(f"Skipping enrolled photo {name}/{image}: {e}")
                    continue

                embeddings[name].append(embedder([img])[0].squeeze())

        return embeddings

    def finish_build(self) -> dict[str, list[np.ndarray]] | None:
        """The embeddings once the background build is done, else None."""
        if self.model_builder_queue is None:
            return None

        try:
            result = self.model_builder_queue.get(timeout=0.1)
        except queue.Empty:
            if (
                not self.build_slow_logged
                and time.monotonic() - self.build_started > BUILD_SLOW_SECONDS
            ):
                self.build_slow_logged = True
                logger.warning(
                    "Loading the Face Library is taking over "
                    f"{BUILD_SLOW_SECONDS} s; nobody is recognized until it is done. "
                    "Check the free GPU memory (nvidia-smi)."
                )
            return None

        self.model_builder_queue = None

        if isinstance(result, Exception):
            self.build_retry_after = time.monotonic() + BUILD_RETRY_SECONDS
            logger.error(
                "The Face Library could not be loaded, so nobody is recognized. "
                f"Trying again in {BUILD_RETRY_SECONDS} s: {result}"
            )
            return None

        if self.library_changed:  # out of date already: the next call starts again
            return None

        return result  # type: ignore[no-any-return]

    def health(self) -> str:
        """Black Star: "ok" if faces can be recognized, "empty" if nobody is
        enrolled, else what is wrong: "no_model" or "loading".

        Also continues loading the Face Library, which otherwise waits for a face.
        """
        if not self.landmark_detector:
            self.init_landmark_detector()

        if not self.landmark_detector or getattr(self, "face_embedder", None) is None:
            return "no_model"

        if not getattr(self, "mean_embs", None):
            if not library_has_photos():
                return "empty"

            self.build()

            if not getattr(self, "mean_embs", None):
                return "loading"

        return "ok"

    def self_test(self) -> bool:
        """Black Star: run the face model once on a test pattern."""
        ramp = np.linspace(0, 255, 112, dtype=np.uint8)
        pattern = np.dstack([np.tile(ramp, (112, 1))] * 3)
        embedding = np.asarray(self.face_embedder([pattern])[0])  # type: ignore[attr-defined]
        return bool(np.isfinite(embedding).all() and np.any(embedding))

    @redirect_output_to_logger(logger, logging.DEBUG)  # type: ignore[misc]
    def init_landmark_detector(self) -> None:
        landmark_model = os.path.join(MODEL_CACHE_DIR, "facedet/landmarkdet.yaml")

        if os.path.exists(landmark_model):
            landmark_detector = cv2.face.createFacemarkLBF()
            landmark_detector.loadModel(landmark_model)
            self.landmark_detector = landmark_detector

    def align_face(
        self,
        image: np.ndarray,
        output_width: int,
        output_height: int,
    ) -> np.ndarray:
        if not self.landmark_detector:
            raise ValueError("Landmark detector not initialized")

        # landmark is run on grayscale images
        if image.ndim == 3:
            land_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            land_image = image

        _, lands = self.landmark_detector.fit(
            land_image, np.array([(0, 0, land_image.shape[1], land_image.shape[0])])
        )
        landmarks: np.ndarray = lands[0][0]

        # get landmarks for eyes
        leftEyePts = landmarks[42:48]
        rightEyePts = landmarks[36:42]

        # compute the center of mass for each eye
        leftEyeCenter = leftEyePts.mean(axis=0).astype("int")
        rightEyeCenter = rightEyePts.mean(axis=0).astype("int")

        # compute the angle between the eye centroids
        dY = rightEyeCenter[1] - leftEyeCenter[1]
        dX = rightEyeCenter[0] - leftEyeCenter[0]
        angle = np.degrees(np.arctan2(dY, dX)) - 180

        # compute the desired right eye x-coordinate based on the
        # desired x-coordinate of the left eye
        desiredRightEyeX = 1.0 - 0.35

        # determine the scale of the new resulting image by taking
        # the ratio of the distance between eyes in the *current*
        # image to the ratio of distance between eyes in the
        # *desired* image
        dist = np.sqrt((dX**2) + (dY**2))
        desiredDist = desiredRightEyeX - 0.35
        desiredDist *= output_width
        scale = desiredDist / dist

        # compute center (x, y)-coordinates (i.e., the median point)
        # between the two eyes in the input image
        # grab the rotation matrix for rotating and scaling the face
        eyesCenter = (
            int((leftEyeCenter[0] + rightEyeCenter[0]) // 2),
            int((leftEyeCenter[1] + rightEyeCenter[1]) // 2),
        )
        M = cv2.getRotationMatrix2D(eyesCenter, angle, scale)

        # update the translation component of the matrix
        tX = output_width * 0.5
        tY = output_height * 0.35
        M[0, 2] += tX - eyesCenter[0]
        M[1, 2] += tY - eyesCenter[1]

        # apply the affine transformation
        return cv2.warpAffine(
            image, M, (output_width, output_height), flags=cv2.INTER_CUBIC
        )

    def get_blur_confidence_reduction(self, input: np.ndarray) -> float:
        """Calculates the reduction in confidence based on the blur of the image."""
        if not self.config.face_recognition.blur_confidence_filter:
            return 0.0

        variance = cv2.Laplacian(input, cv2.CV_64F).var()
        logger.debug(f"face detected with blurriness {variance}")

        if variance < 120:  # image is very blurry
            return 0.06
        elif variance < 160:  # image moderately blurry
            return 0.04
        elif variance < 200:  # image is slightly blurry
            return 0.02
        elif variance < 250:  # image is mostly clear
            return 0.01
        else:
            return 0.0


def library_has_photos() -> bool:
    """Black Star: True if at least one person is enrolled with a photo."""
    try:
        return any(
            entry.is_dir() and entry.name != "train" and any(os.scandir(entry.path))
            for entry in os.scandir(FACE_DIR)
        )
    except FileNotFoundError:
        return False


def build_class_mean(
    embs: list[np.ndarray],
    trim: float = 0.15,
    outlier_threshold: float = 0.30,
    min_keep_frac: float = 0.7,
    max_iters: int = 3,
) -> np.ndarray:
    """Build a class-mean embedding with two-layer outlier protection.

    Layer 1 (iterative, vector-wise): drop whole embeddings whose cosine
    similarity to the current class mean is below ``outlier_threshold``.
    Catches mislabeled or corrupted training samples (wrong face in the
    folder, full-frame screenshots, extreme crops) that per-dimension
    trimming cannot detect.

    Layer 2 (per-dimension): ``scipy.stats.trim_mean`` on the retained set
    to smooth per-component noise (lighting, expression, alignment jitter).

    Collections with fewer than 5 images bypass outlier rejection — too few
    samples to establish a reliable class center.
    """
    arr = np.stack(embs, axis=0)

    if len(arr) < 5:
        return np.asarray(stats.trim_mean(arr, trim, axis=0))

    keep = np.ones(len(arr), dtype=bool)
    floor = max(5, int(np.ceil(min_keep_frac * len(arr))))

    for _ in range(max_iters):
        mean = stats.trim_mean(arr[keep], trim, axis=0)
        m_norm = mean / (np.linalg.norm(mean) + 1e-9)
        e_norms = arr / (np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9)
        cos = e_norms @ m_norm
        new_keep = cos >= outlier_threshold

        if new_keep.sum() < floor:
            top = np.argsort(-cos)[:floor]
            new_keep = np.zeros(len(arr), dtype=bool)
            new_keep[top] = True

        if np.array_equal(new_keep, keep):
            break
        keep = new_keep

    dropped = int((~keep).sum())

    if dropped:
        logger.debug(
            f"Vector-wise outlier filter dropped {dropped}/{len(arr)} embeddings"
        )

    return np.asarray(stats.trim_mean(arr[keep], trim, axis=0))


def similarity_to_confidence(
    cosine_similarity: float,
    median: float = 0.3,
    range_width: float = 0.6,
    slope_factor: float = 12,
) -> float:
    """
    Default sigmoid function to map cosine similarity to confidence.

    Args:
        cosine_similarity (float): The input cosine similarity.
        median (float): Assumed median of cosine similarity distribution.
        range_width (float): Assumed range of cosine similarity distribution (90th percentile - 10th percentile).
        slope_factor (float): Adjusts the steepness of the curve.

    Returns:
        float: The confidence score.
    """

    # Calculate slope and bias
    slope = slope_factor / range_width
    bias = median

    # Calculate confidence
    confidence: float = 1 / (1 + np.exp(-slope * (cosine_similarity - bias)))
    return confidence


class FaceNetRecognizer(FaceRecognizer):
    similarity_median = 0.5  # same calibration as classify()

    def __init__(self, config: FrigateConfig):
        super().__init__(config)
        self.mean_embs: dict[str, np.ndarray] = {}
        self.face_embedder: FaceNetEmbedding = FaceNetEmbedding()
        self.model_builder_queue: queue.Queue | None = None

    def clear(self) -> None:
        self.mean_embs = {}
        self.library_changed = True

    def run_build_task(self) -> None:
        self.start_build(self.face_embedder)

    def build(self) -> None:
        if not self.landmark_detector:
            self.init_landmark_detector()
            return None

        if self.model_builder_queue is None:
            self.run_build_task()
            return

        face_embeddings_map = self.finish_build()

        if not face_embeddings_map:
            return

        for name, embs in face_embeddings_map.items():
            if embs:
                self.mean_embs[name] = build_class_mean(embs)

        logger.debug("Finished building ArcFace model")

    def classify(self, face_image: np.ndarray) -> tuple[str, float] | None:
        if not self.landmark_detector:
            return None

        if not self.mean_embs:
            self.build()

            if not self.mean_embs:
                return None

        # face recognition is best run on grayscale images

        # get blur factor before aligning face
        blur_reduction = self.get_blur_confidence_reduction(face_image)

        # align face and run recognition
        img = self.align_face(face_image, face_image.shape[1], face_image.shape[0])
        embedding = self.face_embedder([img])[0].squeeze()

        score: float = 0
        label = ""

        for name, mean_emb in self.mean_embs.items():
            dot_product = np.dot(embedding, mean_emb)
            magnitude_A = np.linalg.norm(embedding)
            magnitude_B = np.linalg.norm(mean_emb)

            cosine_similarity = dot_product / (magnitude_A * magnitude_B)
            confidence = similarity_to_confidence(
                cosine_similarity, median=0.5, range_width=0.6
            )

            if confidence > score:
                score = confidence
                label = name

        return label, max(0, round(score - blur_reduction, 2))


class OnnxFaceRecognizer(FaceRecognizer):
    """Black Star: class-mean recognizer for the 112x112 ONNX embedders."""

    embedder_class: type[
        ArcfaceEmbedding | AuraFaceEmbedding | SFaceEmbedding | CustomFaceEmbedding
    ] = ArcfaceEmbedding
    model_label = "ArcFace"

    def __init__(self, config: FrigateConfig):
        super().__init__(config)
        self.mean_embs: dict[str, np.ndarray] = {}
        self.model_builder_queue: queue.Queue | None = None
        self.face_embedder: OnnxFaceEmbedding | None = None

        try:
            self.face_embedder = self.embedder_class(config.face_recognition)
        except Exception as e:
            # e.g. a custom model path that does not exist: keep the NVR running
            # with face recognition unable to match anyone, and say why.
            logger.error(f"{self.model_label} face model could not be loaded: {e}")

    def clear(self) -> None:
        self.mean_embs = {}
        self.library_changed = True

    def run_build_task(self) -> None:
        if self.face_embedder is None:
            return

        self.start_build(self.face_embedder)

    def build(self) -> None:
        if not self.landmark_detector:
            self.init_landmark_detector()
            return None

        if self.model_builder_queue is None:
            self.run_build_task()
            return

        face_embeddings_map = self.finish_build()

        if not face_embeddings_map:
            return

        for name, embs in face_embeddings_map.items():
            if embs:
                self.mean_embs[name] = build_class_mean(embs)

        logger.debug(f"Finished building {self.model_label} model")

    def classify(self, face_image: np.ndarray) -> tuple[str, float] | None:
        if not self.landmark_detector or self.face_embedder is None:
            return None

        if not self.mean_embs:
            self.build()

            if not self.mean_embs:
                return None

        # face recognition is best run on grayscale images

        # get blur reduction before aligning face
        blur_reduction = self.get_blur_confidence_reduction(face_image)

        # align face and run recognition
        img = self.align_face(face_image, face_image.shape[1], face_image.shape[0])
        embedding = self.face_embedder([img])[0].squeeze()  # type: ignore[arg-type]

        score: float = 0
        label = ""

        for name, mean_emb in self.mean_embs.items():
            dot_product = np.dot(embedding, mean_emb)
            magnitude_A = np.linalg.norm(embedding)
            magnitude_B = np.linalg.norm(mean_emb)

            cosine_similarity = dot_product / (magnitude_A * magnitude_B)
            confidence = similarity_to_confidence(
                cosine_similarity, median=self.similarity_median
            )

            if confidence > score:
                score = confidence
                label = name

        return label, max(0, round(score - blur_reduction, 2))


class ArcFaceRecognizer(OnnxFaceRecognizer):
    """InsightFace glintr100 (non-commercial research licence)."""


class AuraFaceRecognizer(OnnxFaceRecognizer):
    """Black Star: fal AuraFace v1 (Apache 2.0). ArcFace-style embeddings.

    AuraFace scores every pair higher than ArcFace does (different people
    averaged 0.48 cosine against ArcFace's 0.26 on the same faces), so ArcFace's
    0.3 centre would let most strangers reach 0.9 confidence. 0.58 lets through
    the same share of different-person pairs as ArcFace at 0.9 (measured on
    Black Star test footage, 2026-12-09; re-check on site).
    """

    embedder_class = AuraFaceEmbedding
    model_label = "AuraFace"
    similarity_median = 0.58


class SFaceRecognizer(OnnxFaceRecognizer):
    """Black Star: OpenCV Zoo SFace (Apache 2.0).

    Centred at 0.56 so that, like ArcFace at 0.9 confidence, it lets through
    the same share of different-person pairs (measured on Black Star test
    footage, 2026-12-09; re-check on site).
    """

    embedder_class = SFaceEmbedding
    model_label = "SFace"
    similarity_median = 0.56


class CustomFaceRecognizer(OnnxFaceRecognizer):
    """Black Star: operator-supplied ONNX model (custom_model_path)."""

    embedder_class = CustomFaceEmbedding
    model_label = "Custom"


def create_face_recognizer(config: FrigateConfig) -> FaceRecognizer:
    """Black Star: build the recognizer for face_recognition.model / model_size."""
    recognizers: dict[FaceModelEnum, type[FaceRecognizer]] = {
        FaceModelEnum.facenet: FaceNetRecognizer,
        FaceModelEnum.arcface: ArcFaceRecognizer,
        FaceModelEnum.auraface: AuraFaceRecognizer,
        FaceModelEnum.sface: SFaceRecognizer,
        FaceModelEnum.custom: CustomFaceRecognizer,
    }
    return recognizers[config.face_recognition.resolved_model()](config)
