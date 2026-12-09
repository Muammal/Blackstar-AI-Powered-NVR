"""Black Star: head pose and quality of a face, for the guided enrollment scan.

Uses the five landmarks the YuNet face detector already returns (eyes, nose
tip, mouth corners):

* ``yaw``   = horizontal offset of the nose from the midpoint between the
  eyes, in units of eye distance. ~0 facing the camera; the sign flips
  when the head turns the other way. Measured on real frames: |yaw| <= 0.12
  facing the camera, 0.23-1.6 when turned.
* ``pitch`` = vertical position of the nose between the eye line (0) and the
  mouth line (1). ~0.55-0.73 facing the camera; lower when tilting up,
  higher when tilting down.

The scan compares each frame against the person's own frontal baseline, so
these heuristics do not need per-camera calibration.
"""

import os

import cv2
import numpy as np

from frigate.const import MODEL_CACHE_DIR

FACE_DETECTOR_MODEL = os.path.join(MODEL_CACHE_DIR, "facedet/facedet.onnx")

MIN_DETECTION_SCORE = 0.6
# a second face at least this fraction of the main face's width = ambiguous
SECOND_FACE_RATIO = 0.6


def pose_from_landmarks(landmarks: np.ndarray) -> tuple[float, float]:
    """(yaw, pitch) from YuNet's 5 landmarks: right eye, left eye, nose,
    right mouth corner, left mouth corner, as a (5, 2) array of x, y."""
    right_eye, left_eye, nose, right_mouth, left_mouth = landmarks
    eye_mid = (right_eye + left_eye) / 2
    mouth_mid = (right_mouth + left_mouth) / 2
    eye_dist = max(float(np.linalg.norm(left_eye - right_eye)), 1.0)
    yaw = float(nose[0] - eye_mid[0]) / eye_dist
    pitch = float(nose[1] - eye_mid[1]) / max(float(mouth_mid[1] - eye_mid[1]), 1.0)
    return yaw, pitch


class FacePoseAnalyzer:
    """Finds the main face in an image and reports its pose and quality."""

    def __init__(self, model_path: str = FACE_DETECTOR_MODEL) -> None:
        if not os.path.exists(model_path):
            raise FileNotFoundError(model_path)
        self.detector = cv2.FaceDetectorYN.create(
            model_path, "", (320, 320), MIN_DETECTION_SCORE, 0.3
        )

    def analyze(self, image: np.ndarray) -> dict:
        height, width = image.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(image)

        if faces is None or len(faces) == 0:
            return {"face": False, "faces": 0}

        ranked = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
        main = ranked[0]
        others = [f for f in ranked[1:] if f[2] >= SECOND_FACE_RATIO * main[2]]

        x, y, w, h = (int(v) for v in main[:4])
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + w, width), min(y + h, height)
        crop = image[y0:y1, x0:x1]
        sharpness = (
            float(
                cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
            )
            if crop.size
            else 0.0
        )

        yaw, pitch = pose_from_landmarks(main[4:14].reshape(5, 2))

        return {
            "face": True,
            "faces": 1 + len(others),
            "width": int(w),
            "sharpness": round(sharpness, 1),
            "yaw": round(yaw, 3),
            "pitch": round(pitch, 3),
            "score": round(float(main[14]), 3),
        }
