"""Black Star: the face embedding models a deployment can choose from.

Each entry records where the weights come from and what their licence allows,
so the NVR can say so in its log and the README/UI can say the same.
Licence notes are a summary, not legal advice: check the source before selling.
"""

from dataclasses import dataclass
from enum import Enum

from frigate.config.classification import FaceModelEnum


class CommercialUse(str, Enum):
    allowed = "allowed"  # licence explicitly permits commercial use
    not_allowed = "not_allowed"  # licence forbids it without a separate licence
    unverified = "unverified"  # nobody has confirmed the weights' terms
    your_responsibility = "your_responsibility"  # weights supplied by the operator


@dataclass(frozen=True)
class FaceModelInfo:
    title: str
    licence: str
    commercial_use: CommercialUse
    restrictions: str
    accuracy: str
    hardware: str
    source: str


FACE_MODELS: dict[FaceModelEnum, FaceModelInfo] = {
    FaceModelEnum.facenet: FaceModelInfo(
        title="FaceNet (small)",
        licence="Unverified",
        commercial_use=CommercialUse.unverified,
        restrictions=(
            "Licence of the weights is not confirmed and FaceNet models are usually "
            "trained on research-only face datasets. Check before commercial use."
        ),
        accuracy="Lowest of the built-in models; fine for a few well-lit, frontal faces.",
        hardware="CPU",
        source="github.com/NickM-27/facenet-onnx (facenet.tflite)",
    ),
    FaceModelEnum.arcface: FaceModelInfo(
        title="ArcFace glintr100 (large)",
        licence="InsightFace: non-commercial research only",
        commercial_use=CommercialUse.not_allowed,
        restrictions=(
            "Selling, renting or deploying it for a client (paid or free) needs a "
            "commercial licence from InsightFace (recognition-oss-pack@insightface.ai). "
            "Fine for internal tests and demonstrations."
        ),
        accuracy="Most accurate, including side views and age gaps.",
        hardware="GPU recommended",
        source="github.com/NickM-27/facenet-onnx (arcface.onnx, InsightFace glintr100)",
    ),
    FaceModelEnum.auraface: FaceModelInfo(
        title="AuraFace v1",
        licence="Apache 2.0",
        commercial_use=CommercialUse.allowed,
        restrictions=(
            "Commercial use allowed; keep the Apache 2.0 notice. Publisher says it was "
            "trained on a commercial dataset that may not cover every ethnicity well; "
            "test it at the site."
        ),
        accuracy="Close to ArcFace on frontal faces, weaker on side views and age gaps.",
        hardware="GPU recommended",
        source="huggingface.co/fal/AuraFace-v1 (glintr100.onnx)",
    ),
    FaceModelEnum.sface: FaceModelInfo(
        title="SFace (OpenCV Zoo)",
        licence="Apache 2.0",
        commercial_use=CommercialUse.allowed,
        restrictions=(
            "Files are Apache 2.0, but the training dataset is not documented and the "
            "SFace paper trained on research-only datasets. Have the training data "
            "checked before relying on it commercially."
        ),
        accuracy="Weaker than ArcFace/AuraFace; small and fast.",
        hardware="CPU",
        source="huggingface.co/opencv/face_recognition_sface (2021dec)",
    ),
    FaceModelEnum.custom: FaceModelInfo(
        title="Custom model",
        licence="Set by whoever supplied the file",
        commercial_use=CommercialUse.your_responsibility,
        restrictions=(
            "Your own or separately licensed ONNX model (for example a commercially "
            "licensed InsightFace model, or one fine-tuned on consented client data). "
            "You are responsible for its licence and for the data it was trained on."
        ),
        accuracy="Depends on the model.",
        hardware="Depends on the model",
        source="custom_model_path",
    ),
}


def licence_summary(model: FaceModelEnum) -> str:
    """One log line describing the model and its licence."""
    info = FACE_MODELS[model]
    return (
        f"Face model: {info.title}. Licence: {info.licence}. "
        f"Commercial use: {info.commercial_use.value.replace('_', ' ')}. "
        f"{info.restrictions}"
    )
