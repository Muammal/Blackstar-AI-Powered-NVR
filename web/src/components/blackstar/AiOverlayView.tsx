import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import AutoUpdatingCameraImage from "@/components/camera/AutoUpdatingCameraImage";
import { CameraConfig } from "@/types/frigateConfig";
import { cn } from "@/lib/utils";

type AiOverlayViewProps = {
  camera: CameraConfig;
  className?: string;
};

/**
 * Black Star: live view annotated by the server with what the AI sees -
 * every detected object boxed and labelled, recognized people in green and
 * unauthorized people in red. Refreshes as fast as frames can be fetched.
 */
export default function AiOverlayView({
  camera,
  className,
}: AiOverlayViewProps) {
  const { t } = useTranslation(["views/live"]);

  const searchParams = useMemo(
    () =>
      new URLSearchParams([
        ["bbox", "1"],
        ["timestamp", "0"],
        ["zones", "0"],
        ["mask", "0"],
        ["motion", "0"],
        ["regions", "0"],
      ]),
    [],
  );

  return (
    <div className={cn("relative size-full", className)}>
      <AutoUpdatingCameraImage
        camera={camera.name}
        searchParams={searchParams}
        showFps={false}
        className="flex size-full items-center justify-center"
        cameraClasses="relative max-h-full max-w-full rounded-lg"
      />
      <div className="pointer-events-none absolute left-3 top-3 flex flex-col gap-1 rounded-md bg-black/70 px-2.5 py-2 text-xs text-white">
        <div className="flex items-center gap-1.5 font-semibold">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-red-500 opacity-75" />
            <span className="relative inline-flex size-2 rounded-full bg-red-500" />
          </span>
          {t("aiOverlay.live")}
        </div>
        <LegendItem
          className="border-green-500"
          label={t("aiOverlay.authorized")}
        />
        <LegendItem
          className="border-red-500"
          label={t("aiOverlay.unauthorized")}
        />
        <LegendItem
          className="border-white/80"
          label={t("aiOverlay.detected")}
        />
      </div>
    </div>
  );
}

function LegendItem({
  className,
  label,
}: {
  className: string;
  label: string;
}) {
  return (
    <div className="flex items-center gap-1.5">
      <span
        className={cn("inline-block size-3 rounded-sm border-2", className)}
      />
      {label}
    </div>
  );
}
