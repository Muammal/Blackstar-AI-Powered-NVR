// Black Star: rules for the guided multi-angle face scan.
//
// Each frame is analysed by the server (POST faces/enroll/analyze), which
// returns the head pose measured from facial landmarks:
//   yaw   ~0 facing the camera, grows (either sign) as the head turns
//   pitch ~0.55-0.73 facing the camera, lower tilting up, higher tilting down
// Thresholds were calibrated on real frames. Poses are judged relative to
// the person's own frontal baseline from the first step.

export type FrameAnalysis = {
  face: boolean;
  faces: number;
  width?: number;
  sharpness?: number;
  yaw?: number;
  pitch?: number;
};

export type ScanStepId = "front" | "turn1" | "turn2" | "up" | "down";

export const SCAN_STEPS: ScanStepId[] = [
  "front",
  "turn1",
  "turn2",
  "up",
  "down",
];

/** Photos collected per pose; the person keeps moving between them. */
export const CAPTURES_PER_STEP = 3;

const MIN_FACE_WIDTH = 80;
const MIN_SHARPNESS = 40;
const FRONT_MAX_YAW = 0.12;
const TURN_MIN_DELTA = 0.25;
const TILT_MIN_DELTA = 0.13;
const TILT_MAX_YAW_DRIFT = 0.2;
/** Captures within one pose must differ this much: the person must move. */
const MIN_MOVEMENT = 0.04;

export type ScanState = {
  baseYaw: number;
  basePitch: number;
  /** direction of the first turn (+1 / -1); the second turn must be opposite */
  firstTurnSign: number;
  /** pose of the previous accepted capture in the current step */
  last?: { yaw: number; pitch: number };
};

export type Verdict =
  | { accept: true }
  | {
      accept: false;
      feedback:
        | "noFace"
        | "multipleFaces"
        | "tooFar"
        | "blurry"
        | "lookStraight"
        | "turnMore"
        | "turnOtherWay"
        | "tiltUpMore"
        | "tiltDownMore"
        | "keepMoving";
    };

export function initialScanState(): ScanState {
  return { baseYaw: 0, basePitch: 0.64, firstTurnSign: 0 };
}

export function evaluateFrame(
  frame: FrameAnalysis,
  step: ScanStepId,
  state: ScanState,
): Verdict {
  if (!frame.face) return { accept: false, feedback: "noFace" };
  if (frame.faces > 1) return { accept: false, feedback: "multipleFaces" };
  if ((frame.width ?? 0) < MIN_FACE_WIDTH)
    return { accept: false, feedback: "tooFar" };
  if ((frame.sharpness ?? 0) < MIN_SHARPNESS)
    return { accept: false, feedback: "blurry" };

  const yaw = frame.yaw ?? 0;
  const pitch = frame.pitch ?? 0;
  const dYaw = yaw - state.baseYaw;
  const dPitch = pitch - state.basePitch;

  switch (step) {
    case "front":
      if (Math.abs(yaw) > FRONT_MAX_YAW)
        return { accept: false, feedback: "lookStraight" };
      break;
    case "turn1":
      if (Math.abs(dYaw) < TURN_MIN_DELTA)
        return { accept: false, feedback: "turnMore" };
      break;
    case "turn2":
      if (Math.sign(dYaw) === state.firstTurnSign)
        return { accept: false, feedback: "turnOtherWay" };
      if (Math.abs(dYaw) < TURN_MIN_DELTA)
        return { accept: false, feedback: "turnMore" };
      break;
    case "up":
      if (Math.abs(dYaw) > TILT_MAX_YAW_DRIFT)
        return { accept: false, feedback: "lookStraight" };
      if (dPitch > -TILT_MIN_DELTA)
        return { accept: false, feedback: "tiltUpMore" };
      break;
    case "down":
      if (Math.abs(dYaw) > TILT_MAX_YAW_DRIFT)
        return { accept: false, feedback: "lookStraight" };
      if (dPitch < TILT_MIN_DELTA)
        return { accept: false, feedback: "tiltDownMore" };
      break;
  }

  if (
    state.last &&
    Math.abs(yaw - state.last.yaw) + Math.abs(pitch - state.last.pitch) <
      MIN_MOVEMENT
  ) {
    return { accept: false, feedback: "keepMoving" };
  }

  return { accept: true };
}

/** Update the scan state after a frame for ``step`` was accepted. */
export function recordAccepted(
  frame: FrameAnalysis,
  step: ScanStepId,
  state: ScanState,
  acceptedInStep: number,
): ScanState {
  const yaw = frame.yaw ?? 0;
  const pitch = frame.pitch ?? 0;
  const next = { ...state, last: { yaw, pitch } };

  if (step === "front") {
    // running mean of the frontal captures is the person's baseline
    const n = acceptedInStep + 1;
    next.baseYaw = (state.baseYaw * acceptedInStep + yaw) / n;
    next.basePitch =
      acceptedInStep === 0
        ? pitch
        : (state.basePitch * acceptedInStep + pitch) / n;
  }

  if (step === "turn1" && state.firstTurnSign === 0) {
    next.firstTurnSign = Math.sign(yaw - state.baseYaw) || 1;
  }

  return next;
}
