"""Black Star: passive liveness check against photos and screens held up to a camera.

Two small MiniFASNet models (Minivision Silent-Face-Anti-Spoofing, Apache 2.0, see
liveness_models/README.md) look at the face with surrounding context, at 2.7x and 4x the
face box, and score how likely it is a real face rather than a print or a display. Their
real-face probabilities are averaged. Scores are averaged again over several captures of the
same tracked person before ``LivenessTracker`` decides.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from enum import Enum

import cv2
import numpy as np

logger = logging.getLogger(__name__)

MODEL_DIR = os.path.join(os.path.dirname(__file__), "liveness_models")
# (file, context scale around the face box)
MODELS = (
    ("minifasnet_v2_2.7.onnx", 2.7),
    ("minifasnet_v1se_4.0.onnx", 4.0),
)
INPUT_SIZE = 80
REAL_CLASS = 1


def context_box(
    frame_w: int, frame_h: int, box: tuple[int, int, int, int], scale: float
) -> tuple[int, int, int, int]:
    """The face box (x1, y1, x2, y2) grown by ``scale`` around its centre and shifted to
    stay inside the frame, as the models were trained (Minivision CropImage)."""
    x1, y1, x2, y2 = box
    box_w, box_h = max(1, x2 - x1), max(1, y2 - y1)
    scale = min((frame_h - 1) / box_h, (frame_w - 1) / box_w, scale)
    new_w, new_h = box_w * scale, box_h * scale
    cx, cy = x1 + box_w / 2, y1 + box_h / 2

    left, top = cx - new_w / 2, cy - new_h / 2
    right, bottom = cx + new_w / 2, cy + new_h / 2
    if left < 0:
        right -= left
        left = 0
    if top < 0:
        bottom -= top
        top = 0
    if right > frame_w - 1:
        left -= right - frame_w + 1
        right = frame_w - 1
    if bottom > frame_h - 1:
        top -= bottom - frame_h + 1
        bottom = frame_h - 1
    return int(left), int(top), int(right), int(bottom)


def softmax(logits: np.ndarray) -> np.ndarray:
    e = np.exp(logits - logits.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)


class LivenessModel:
    """Scores one face: probability (0-1) that it is a real face."""

    def __init__(self, model_dir: str = MODEL_DIR) -> None:
        import onnxruntime as ort  # only loaded when liveness is enabled

        self.sessions = []
        for file_name, scale in MODELS:
            session = ort.InferenceSession(
                os.path.join(model_dir, file_name),
                providers=["CPUExecutionProvider"],  # ~1 ms each; keep the GPU free
            )
            self.sessions.append((session, session.get_inputs()[0].name, scale))

    def score(
        self, bgr_frame: np.ndarray, face_box: tuple[int, int, int, int]
    ) -> float:
        h, w = bgr_frame.shape[:2]
        total = 0.0
        for session, input_name, scale in self.sessions:
            x1, y1, x2, y2 = context_box(w, h, face_box, scale)
            patch = bgr_frame[y1 : y2 + 1, x1 : x2 + 1]
            if patch.size == 0:
                return 1.0  # cannot judge: never accuse on an empty crop
            patch = cv2.resize(patch, (INPUT_SIZE, INPUT_SIZE))
            tensor = patch.astype(np.float32).transpose(2, 0, 1)[None]  # 0-255, BGR
            logits = session.run(None, {input_name: tensor})[0][0]
            total += float(softmax(logits)[REAL_CLASS])
        return total / len(self.sessions)


class Verdict(str, Enum):
    undecided = "undecided"
    live = "live"
    spoof = "spoof"


@dataclass
class LivenessTracker:
    """Collects scores per tracked person and decides once enough captures are in."""

    threshold: float
    min_frames: int
    scores: dict[str, list[float]] = field(default_factory=dict)

    def add(self, object_id: str, score: float) -> Verdict:
        history = self.scores.setdefault(object_id, [])
        history.append(score)
        del history[:-10]  # the latest captures matter most
        return self.verdict(object_id)

    def verdict(self, object_id: str) -> Verdict:
        history = self.scores.get(object_id, [])
        if len(history) < self.min_frames:
            return Verdict.undecided
        mean = sum(history) / len(history)
        return Verdict.live if mean >= self.threshold else Verdict.spoof

    def mean(self, object_id: str) -> float | None:
        history = self.scores.get(object_id)
        return sum(history) / len(history) if history else None

    def forget(self, object_id: str) -> None:
        self.scores.pop(object_id, None)
