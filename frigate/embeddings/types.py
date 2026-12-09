from enum import Enum


class EmbeddingTypeEnum(str, Enum):
    thumbnail = "thumbnail"
    description = "description"


class EnrichmentModelTypeEnum(str, Enum):
    arcface = "arcface"
    facenet = "facenet"
    # Black Star: other selectable face embedding models
    auraface = "auraface"
    sface = "sface"
    custom_face = "custom_face"
    jina_v1 = "jina_v1"
    jina_v2 = "jina_v2"
    paddleocr = "paddleocr"
    yolov9_license_plate = "yolov9_license_plate"
