import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import axios from "axios";
import useSWR from "swr";
import { LuCamera } from "react-icons/lu";
import { baseUrl } from "@/api/baseUrl";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { FrigateConfig } from "@/types/frigateConfig";

const DEVICE = "__device__";

type FaceCameraCaptureProps = {
  /** Called with the captured frame; the server finds and crops the face. */
  onCapture: (file: File) => void;
  busy?: boolean;
};

/**
 * Black Star: take an enrollment photo from one of the NVR's cameras (e.g. a
 * reception camera) or from this device's own webcam.
 */
export default function FaceCameraCapture({
  onCapture,
  busy = false,
}: FaceCameraCaptureProps) {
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

  const [source, setSource] = useState<string>("");
  const [tick, setTick] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);

  useEffect(() => {
    if (!source && cameras.length) {
      setSource(cameras[0]);
    }
  }, [cameras, source]);

  // refresh the NVR camera preview about once per second
  useEffect(() => {
    if (!source || source === DEVICE) {
      return;
    }
    const id = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [source]);

  // start / stop this device's webcam
  useEffect(() => {
    if (source !== DEVICE) {
      return;
    }
    let cancelled = false;
    setError(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      setError(t("capture.deviceUnavailable"));
      return;
    }

    navigator.mediaDevices
      .getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } },
      })
      .then((stream) => {
        if (cancelled) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
        }
      })
      .catch(() => setError(t("capture.deviceDenied")));

    return () => {
      cancelled = true;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    };
  }, [source, t]);

  const capture = useCallback(async () => {
    setError(null);
    try {
      let blob: Blob | null = null;

      if (source === DEVICE) {
        const video = videoRef.current;
        if (!video || !video.videoWidth) {
          throw new Error("no video");
        }
        const canvas = document.createElement("canvas");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext("2d")?.drawImage(video, 0, 0);
        blob = await new Promise<Blob | null>((resolve) =>
          canvas.toBlob(resolve, "image/jpeg", 0.95),
        );
      } else {
        const resp = await axios.get(`${source}/latest.jpg`, {
          responseType: "blob",
          params: { cache: Date.now() },
        });
        blob = resp.data as Blob;
      }

      if (!blob) {
        throw new Error("empty capture");
      }
      onCapture(
        new File([blob], `capture-${Date.now()}.jpg`, { type: "image/jpeg" }),
      );
    } catch {
      setError(t("capture.failed"));
    }
  }, [onCapture, source, t]);

  return (
    <div className="flex flex-col gap-3">
      <Select value={source} onValueChange={setSource}>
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
            className="size-full object-contain"
          />
        ) : source ? (
          <img
            src={`${baseUrl}api/${source}/latest.webp?h=480&t=${tick}`}
            alt={t("capture.preview")}
            className="size-full object-contain"
          />
        ) : null}
      </div>

      <p className="text-sm text-muted-foreground">{t("capture.hint")}</p>
      {error && <p className="text-sm text-destructive-foreground">{error}</p>}

      <div className="flex justify-end">
        <Button variant="select" disabled={!source || busy} onClick={capture}>
          <LuCamera className="mr-2 size-4" />
          {t("capture.takePhoto")}
        </Button>
      </div>
    </div>
  );
}
