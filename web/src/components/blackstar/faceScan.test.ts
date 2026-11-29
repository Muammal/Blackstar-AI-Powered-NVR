import { describe, expect, it } from "vitest";
import {
  FrameAnalysis,
  ScanStepId,
  evaluateFrame,
  initialScanState,
  recordAccepted,
} from "./faceScan";

const frame = (
  yaw: number,
  pitch: number,
  extra: Partial<FrameAnalysis> = {},
) =>
  ({
    face: true,
    faces: 1,
    width: 150,
    sharpness: 120,
    yaw,
    pitch,
    ...extra,
  }) as FrameAnalysis;

describe("evaluateFrame quality checks", () => {
  const state = initialScanState();
  it("rejects frames without a usable single face", () => {
    expect(evaluateFrame({ face: false, faces: 0 }, "front", state)).toEqual({
      accept: false,
      feedback: "noFace",
    });
    expect(evaluateFrame(frame(0, 0.6, { faces: 2 }), "front", state)).toEqual({
      accept: false,
      feedback: "multipleFaces",
    });
    expect(evaluateFrame(frame(0, 0.6, { width: 60 }), "front", state)).toEqual(
      { accept: false, feedback: "tooFar" },
    );
    expect(
      evaluateFrame(frame(0, 0.6, { sharpness: 20 }), "front", state),
    ).toEqual({ accept: false, feedback: "blurry" });
  });
});

describe("guided scan poses (values from real laptop-camera frames)", () => {
  it("walks through every pose and requires movement", () => {
    let state = initialScanState();
    const accept = (step: ScanStepId, f: FrameAnalysis, n: number) => {
      expect(evaluateFrame(f, step, state)).toEqual({ accept: true });
      state = recordAccepted(f, step, state, n);
    };

    // front: |yaw| <= 0.12
    expect(evaluateFrame(frame(0.23, 0.6), "front", state)).toMatchObject({
      feedback: "lookStraight",
    });
    accept("front", frame(0.0, 0.6), 0);
    expect(evaluateFrame(frame(0.01, 0.6), "front", state)).toMatchObject({
      feedback: "keepMoving",
    });
    accept("front", frame(-0.04, 0.66), 1);
    expect(state.basePitch).toBeCloseTo(0.63);
    state = { ...state, last: undefined };

    // first turn: either direction, at least 0.25 from baseline
    expect(evaluateFrame(frame(-0.15, 0.55), "turn1", state)).toMatchObject({
      feedback: "turnMore",
    });
    accept("turn1", frame(-0.44, 0.44), 0);
    expect(state.firstTurnSign).toBe(-1);
    state = { ...state, last: undefined };

    // second turn must be the opposite way
    expect(evaluateFrame(frame(-0.56, 0.42), "turn2", state)).toMatchObject({
      feedback: "turnOtherWay",
    });
    accept("turn2", frame(0.4, 0.45), 0);
    state = { ...state, last: undefined };

    // up: pitch at least 0.13 below baseline, face roughly frontal
    expect(evaluateFrame(frame(0, 0.55), "up", state)).toMatchObject({
      feedback: "tiltUpMore",
    });
    expect(evaluateFrame(frame(0.4, 0.4), "up", state)).toMatchObject({
      feedback: "lookStraight",
    });
    accept("up", frame(0.02, 0.45), 0);
    state = { ...state, last: undefined };

    // down: pitch at least 0.13 above baseline
    expect(evaluateFrame(frame(0, 0.7), "down", state)).toMatchObject({
      feedback: "tiltDownMore",
    });
    accept("down", frame(0, 0.82), 0);
  });
});
