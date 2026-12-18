import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { isMobile } from "react-device-detect";
import { LuUserX, LuVolume2, LuVolumeX, LuX } from "react-icons/lu";
import useSWR from "swr";
import { useWs } from "@/api/ws";
import { baseUrl } from "@/api/baseUrl";
import { Button } from "@/components/ui/button";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { FrigateConfig } from "@/types/frigateConfig";
import { cn } from "@/lib/utils";

/** Payload published by the backend on the "unauthorized_person" topic. */
export type UnauthorizedAlert = {
  id: string;
  camera: string;
  timestamp: number;
  reason: "unknown" | "expired" | "not_yet_valid" | "spoof";
  name: string | null;
  label: string;
  score: number;
  unknown_faces: number;
  incident_id: string;
  incident_cameras: string[];
  image: string;
};

const MAX_ALERTS = 5;
const SOUND_KEY = "blackstar-unauthorized-sound";

/** Short two-tone chime; silently skipped if the browser blocks audio. */
function playChime() {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext })
        .webkitAudioContext;
    const ctx = new AudioCtx();
    [880, 660].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const start = ctx.currentTime + i * 0.18;
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(0.2, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.16);
      osc.connect(gain).connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.17);
    });
    setTimeout(() => ctx.close(), 600);
  } catch {
    // audio unavailable or blocked until the user interacts with the page
  }
}

/**
 * Black Star: app-wide panel that pops up when the backend reports an
 * unauthorized person (unknown face, or access period not active).
 */
export default function UnauthorizedAlerts() {
  const { t, i18n } = useTranslation(["common"]);
  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });
  const {
    value: { payload },
  } = useWs("unauthorized_person", "");

  const [alerts, setAlerts] = useState<UnauthorizedAlert[]>([]);
  const [soundOn, setSoundOn] = useState(
    () => localStorage.getItem(SOUND_KEY) !== "off",
  );
  const seen = useRef(new Set<string>());

  useEffect(() => {
    if (!payload) {
      return;
    }

    let alert: UnauthorizedAlert;
    try {
      alert =
        typeof payload === "string"
          ? JSON.parse(payload)
          : (payload as UnauthorizedAlert);
    } catch {
      return;
    }

    if (!alert?.id || seen.current.has(alert.id)) {
      return;
    }

    seen.current.add(alert.id);
    setAlerts((current) => [alert, ...current].slice(0, MAX_ALERTS));

    if (soundOn) {
      playChime();
    }
    // only react to new payloads; the sound setting is read at that moment
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [payload]);

  const dismiss = useCallback((id: string) => {
    setAlerts((current) => current.filter((a) => a.id !== id));
  }, []);

  const toggleSound = useCallback(() => {
    setSoundOn((on) => {
      localStorage.setItem(SOUND_KEY, on ? "off" : "on");
      return !on;
    });
  }, []);

  if (alerts.length === 0) {
    return null;
  }

  return (
    <div
      role="alert"
      aria-live="assertive"
      className={cn(
        "fixed z-50 flex flex-col gap-2",
        isMobile ? "inset-x-2 top-2" : "right-4 top-4 w-80",
      )}
    >
      <div className="flex items-center justify-end gap-1">
        <Button
          size="xs"
          variant="ghost"
          aria-label={
            soundOn
              ? t("unauthorizedAlert.muteSound")
              : t("unauthorizedAlert.unmuteSound")
          }
          onClick={toggleSound}
        >
          {soundOn ? (
            <LuVolume2 className="size-4" />
          ) : (
            <LuVolumeX className="size-4" />
          )}
        </Button>
        {alerts.length > 1 && (
          <Button
            size="sm"
            variant="ghost"
            className="h-6 px-2 text-xs"
            onClick={() => setAlerts([])}
          >
            {t("unauthorizedAlert.dismissAll")}
          </Button>
        )}
      </div>

      {alerts.map((alert) => (
        <div
          key={alert.id}
          className="flex gap-3 rounded-lg border border-l-4 border-secondary-highlight border-l-destructive bg-background_alt p-3 shadow-lg"
        >
          <img
            src={`${baseUrl}${alert.image}`}
            alt=""
            className="size-16 shrink-0 rounded-md bg-secondary object-cover"
          />
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-1.5 text-sm font-semibold text-primary">
                <LuUserX className="size-4 shrink-0 text-destructive-foreground" />
                {alert.reason === "unknown"
                  ? t("unauthorizedAlert.title")
                  : alert.label}
              </div>
              <button
                type="button"
                aria-label={t("unauthorizedAlert.dismiss")}
                className="text-muted-foreground hover:text-primary"
                onClick={() => dismiss(alert.id)}
              >
                <LuX className="size-4" />
              </button>
            </div>
            <div className="truncate text-xs capitalize text-primary-variant">
              {resolveCameraName(config, alert.camera)} ·{" "}
              {new Date(alert.timestamp * 1000).toLocaleTimeString(
                i18n.language,
                { hour: "2-digit", minute: "2-digit", second: "2-digit" },
              )}
            </div>
            <div className="mt-0.5 text-xs text-muted-foreground">
              {t(`unauthorizedAlert.reason.${alert.reason}`, {
                count: alert.unknown_faces,
                name: alert.name ?? "",
              })}
            </div>
            <Link
              to={`/security?incident=${alert.incident_id}`}
              onClick={() => dismiss(alert.id)}
              className="mt-1.5 self-start text-xs font-medium text-primary underline-offset-4 hover:underline"
            >
              {t("unauthorizedAlert.track")}
            </Link>
          </div>
        </div>
      ))}
    </div>
  );
}
