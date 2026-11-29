import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import axios from "axios";
import useSWR from "swr";
import {
  LuArrowDown,
  LuArrowLeftRight,
  LuArrowUp,
  LuCheck,
  LuScanFace,
} from "react-icons/lu";
import { baseUrl } from "@/api/baseUrl";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { FrigateConfig } from "@/types/frigateConfig";
import { cn } from "@/lib/utils";
import {
  CAPTURES_PER_STEP,
  FrameAnalysis,
  SCAN_STEPS,
  ScanStepId,
  Verdict,
  evaluateFrame,
  initialScanState,
  recordAccepted,
} from "./faceScan";

const DEVICE = "__device__";
const FRAME_INTERVAL_MS = 350;

const STEP_ICONS: Record<ScanStepId, typeof LuScanFace> = {
  front: LuScanFace,
  turn1: LuArrowLeftRight,
  turn2: LuArrowLeftRight,
  up: LuArrowUp,
  down: LuArrowDown,
};

type Feedback = Extract<Verdict, { accept: false }>["feedback"] | "captured";

type GuidedFaceScanProps = {
  /** Collection the accepted photos are added to. */
  name: string;
  /** Number of photos saved so far (lets the parent clean up on cancel). */
  onProgress?: (saved: number) => void;
  onComplete: (saved: number) => void;
};

/**
 * Black Star: guided multi-angle face enrollment. The person looks straight,
 * turns to each side and tilts up and down while photos are captured
 * automatically; every frame is checked on the server for pose, sharpness
 * and a single face before it is added to the Face Library.
 */
export default function GuidedFaceScan({
  name,
  onProgress,
  onComplete,
}: GuidedFaceScanProps) {
  const { t } = useTranslation(["views/faceLibrary"]);
  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });

  const cameras = useMemo(
    () =>
      Object.values(config?.cameras ?? {})
        .filter((c) => c.enabled_in_config !== false)
        .map((c) => c.name),
    [config],
  );

  const [source, setSource] = useState("");
  const [tick, setTick] = useState(0);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);

  const [scanning, setScanning] = useState(false);
  const [stepIndex, setStepIndex] = useState(0);
  const [counts, setCounts] = useState<number[]>(SCAN_STEPS.map(() => 0));
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [error, setError] = useState<string | null>(null);
  const savedRef = useRef(0);

  const done = stepIndex >= SCAN_STEPS.length;
  const totalNeeded = SCAN_STEPS.length * CAPTURES_PER_STEP;
  const totalSaved = counts.reduce((a, b) => a + b, 0);

  useEffect(() => {
    if (!source && cameras.length) setSource(cameras[0]);
  }, [cameras, source]);

  // refresh the NVR camera preview
  useEffect(() => {
    if (!source || source === DEVICE) return;
    const id = setInterval(() => setTick((n) => n + 1), 500);
    return () => clearInterval(id);
  }, [source]);

  // this device's webcam
  useEffect(() => {
    if (source !== DEVICE) return;
    let stream: MediaStream | null = null;
    let cancelled = false;
    setDeviceError(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      setDeviceError(t("capture.deviceUnavailable"));
      return;
    }

    navigator.mediaDevices
      .getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } },
      })
      .then((s) => {
        if (cancelled) {
          s.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = s;
        if (videoRef.current) videoRef.current.srcObject = s;
      })
      .catch(() => setDeviceError(t("capture.deviceDenied")));

    return () => {
      cancelled = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [source, t]);

  const grabFrame = useCallback(async (): Promise<Blob | null> => {
    if (source === DEVICE) {
      const video = videoRef.current;
      if (!video || !video.videoWidth) return null;
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d")?.drawImage(video, 0, 0);
      return new Promise((resolve) =>
        canvas.toBlob(resolve, "image/jpeg", 0.92),
      );
    }
    const resp = await axios.get(`${source}/latest.jpg`, {
      responseType: "blob",
      params: { cache: Date.now() },
    });
    return resp.data as Blob;
  }, [source]);

  // the scan loop: grab, analyse, judge, save, repeat
  useEffect(() => {
    if (!scanning) return;
    let cancelled = false;

    const run = async () => {
      let state = initialScanState();
      let step = 0;
      const perStep = SCAN_STEPS.map(() => 0);

      while (!cancelled && step < SCAN_STEPS.length) {
        try {
          const blob = await grabFrame();
          if (!blob) {
            await sleep(FRAME_INTERVAL_MS);
            continue;
          }

          const form = new FormData();
          form.append("file", blob, "frame.jpg");
          const { data } = await axios.post<FrameAnalysis>(
            "faces/enroll/analyze",
            form,
          );
          if (cancelled) return;

          const stepId = SCAN_STEPS[step];
          const verdict = evaluateFrame(data, stepId, state);

          if (!verdict.accept) {
            setFeedback(verdict.feedback);
          } else {
            const save = new FormData();
            save.append("file", blob, `scan-${stepId}-${Date.now()}.jpg`);
            await axios.post(`faces/${name}/register`, save);
            if (cancelled) return;

            state = recordAccepted(data, stepId, state, perStep[step]);
            perStep[step] += 1;
            savedRef.current += 1;
            onProgress?.(savedRef.current);
            setCounts([...perStep]);
            setFeedback("captured");

            if (perStep[step] >= CAPTURES_PER_STEP) {
              step += 1;
              state = { ...state, last: undefined };
              setStepIndex(step);
            }
          }
        } catch (e) {
          // the server rejects frames without a usable face; keep going
          if (axios.isAxiosError(e) && e.response?.status === 503) {
            setError(e.response.data?.message ?? t("scan.failed"));
            setScanning(false);
            return;
          }
        }
        await sleep(FRAME_INTERVAL_MS);
      }

      if (!cancelled) {
        setScanning(false);
        onComplete(savedRef.current);
      }
    };

    run();
    return () => {
      cancelled = true;
    };
    // the loop owns its own state; restart only when scanning toggles
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scanning]);

  const start = () => {
    setError(null);
    setFeedback(null);
    setStepIndex(0);
    setCounts(SCAN_STEPS.map(() => 0));
    setScanning(true);
  };

  const currentStep = SCAN_STEPS[Math.min(stepIndex, SCAN_STEPS.length - 1)];

  return (
    <div className="flex flex-col gap-3">
      <Select value={source} onValueChange={setSource} disabled={scanning}>
        <SelectTrigger aria-label={t("capture.source")}>
          <SelectValue placeholder={t("capture.source")} />
        </SelectTrigger>
        <SelectContent>
          {cameras.map((camera) => (
            <SelectItem key={camera} value={camera} className="capitalize">
              {resolveCameraName(config, camera)}
            </SelectItem>
          ))}
          <SelectItem value={DEVICE}>{t("capture.thisDevice")}</SelectItem>
        </SelectContent>
      </Select>

      <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-black">
        {source === DEVICE ? (
          <video
            ref={videoRef}
            autoPlay
            playsInline
            muted
            // mirrored so moving feels natural, like a selfie camera
            className="size-full -scale-x-100 object-contain"
          />
        ) : source ? (
          <img
            src={`${baseUrl}api/${source}/latest.webp?h=480&t=${tick}`}
            alt={t("capture.preview")}
            className="size-full object-contain"
          />
        ) : null}

        <svg
          viewBox="0 0 160 90"
          className="pointer-events-none absolute inset-0 size-full"
          aria-hidden
        >
          <ellipse
            cx="80"
            cy="44"
            rx="19"
            ry="27"
            fill="none"
            stroke="white"
            strokeOpacity={scanning ? 0.9 : 0.5}
            strokeWidth="0.6"
            strokeDasharray="2 1.5"
          />
        </svg>

        {(scanning || done) && (
          <div className="absolute inset-x-0 top-0 bg-black/60 px-3 py-2 text-center text-white">
            <div className="text-base font-semibold">
              {done ? t("scan.complete") : t(`scan.step.${currentStep}`)}
            </div>
            {scanning && feedback && (
              <div
                className={cn(
                  "text-sm",
                  feedback === "captured" ? "text-green-400" : "text-white/80",
                )}
              >
                {t(`scan.feedback.${feedback}`)}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap gap-2">
          {SCAN_STEPS.map((step, i) => {
            const Icon = STEP_ICONS[step];
            const complete = counts[i] >= CAPTURES_PER_STEP;
            return (
              <div
                key={step}
                className={cn(
                  "flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs",
                  complete
                    ? "border-green-600 text-primary"
                    : i === stepIndex && scanning
                      ? "border-selected text-primary"
                      : "border-secondary-highlight text-muted-foreground",
                )}
              >
                {complete ? (
                  <LuCheck className="size-3.5 text-green-500" />
                ) : (
                  <Icon className="size-3.5" />
                )}
                {t(`scan.short.${step}`)}
                <span className="text-muted-foreground">
                  {counts[i]}/{CAPTURES_PER_STEP}
                </span>
              </div>
            );
          })}
        </div>
        <Progress value={(totalSaved / totalNeeded) * 100} />
      </div>

      <p className="text-sm text-muted-foreground">{t("scan.hint")}</p>
      {(deviceError || error) && (
        <p className="text-sm text-destructive-foreground">
          {deviceError || error}
        </p>
      )}

      <div className="flex justify-end gap-2">
        {scanning ? (
          <Button variant="outline" onClick={() => setScanning(false)}>
            {t("scan.stop")}
          </Button>
        ) : (
          !done && (
            <Button
              variant="select"
              disabled={!source || !!deviceError}
              onClick={start}
            >
              <LuScanFace className="mr-2 size-4" />
              {totalSaved > 0 ? t("scan.restart") : t("scan.start")}
            </Button>
          )
        )}
      </div>
    </div>
  );
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
