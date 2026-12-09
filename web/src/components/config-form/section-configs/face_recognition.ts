import type { FieldConditionalMessage, SectionConfigOverrides } from "./types";
import {
  FACE_MODEL_COMMERCIAL,
  FACE_MODELS,
  FaceModel,
  resolveFaceModel,
} from "@/types/frigateConfig";

// Black Star: one message per face model, explaining its licence restrictions.
// Shown under the model field for the model that is selected (or implied by
// model_size when no model is set).
const faceModelMessages: FieldConditionalMessage[] = FACE_MODELS.map(
  (model) => ({
    key: `face-model-${model}`,
    field: "model",
    messageKey: `configMessages.faceRecognition.model_${model}`,
    severity: FACE_MODEL_COMMERCIAL[model] === "allowed" ? "info" : "warning",
    position: "after",
    condition: (ctx) =>
      resolveFaceModel({
        model: (ctx.formData?.model as FaceModel | null | undefined) ?? null,
        model_size: ctx.formData?.model_size === "small" ? "small" : "large",
      }) === model,
  }),
);

const faceRecognition: SectionConfigOverrides = {
  base: {
    sectionDocs: "/configuration/face_recognition",
    messages: [
      {
        key: "global-disabled",
        messageKey: "configMessages.faceRecognition.globalDisabled",
        severity: "warning",
        condition: (ctx) => {
          if (ctx.level !== "camera") return false;
          return ctx.fullConfig.face_recognition?.enabled === false;
        },
      },
      {
        key: "person-not-tracked",
        messageKey: "configMessages.faceRecognition.personNotTracked",
        severity: "info",
        condition: (ctx) => {
          if (ctx.level !== "camera" || !ctx.fullCameraConfig) return false;
          return !ctx.fullCameraConfig.objects?.track?.includes("person");
        },
      },
    ],
    restartRequired: [],
    fieldOrder: ["enabled", "min_area"],
    hiddenFields: [],
    advancedFields: [],
    overrideFields: ["enabled", "min_area"],
  },
  global: {
    fieldOrder: [
      "enabled",
      "model",
      "custom_model_path",
      "model_size",
      "unknown_score",
      "detection_threshold",
      "recognition_threshold",
      "min_area",
      "min_faces",
      "save_attempts",
      "blur_confidence_filter",
      "device",
    ],
    advancedFields: [
      "custom_model_path",
      "model_size",
      "unknown_score",
      "detection_threshold",
      "recognition_threshold",
      "min_area",
      "min_faces",
      "save_attempts",
      "blur_confidence_filter",
      "device",
    ],
    restartRequired: [
      "enabled",
      "model",
      "custom_model_path",
      "model_size",
      "device",
    ],
    fieldMessages: [
      ...faceModelMessages,
      {
        key: "model-size-large",
        field: "model_size",
        messageKey: "configMessages.faceRecognition.modelSizeLarge",
        severity: "info",
        position: "after",
        condition: (ctx) =>
          ctx.formData?.model_size === "large" && !ctx.formData?.model,
      },
    ],
    uiSchema: {
      model: {
        "ui:options": { enumI18nPrefix: "faceModel" },
      },
      model_size: {
        "ui:options": { size: "xs", enumI18nPrefix: "modelSize" },
      },
    },
  },
};

export default faceRecognition;
