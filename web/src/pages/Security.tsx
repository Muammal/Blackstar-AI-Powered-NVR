import { useCallback, useEffect, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import useSWR from "swr";
import axios from "axios";
import { toast } from "sonner";
import { LuShieldAlert, LuTrash2, LuUserX } from "react-icons/lu";
import { baseUrl } from "@/api/baseUrl";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { FrigateConfig } from "@/types/frigateConfig";
import { cn } from "@/lib/utils";

type Sighting = {
  timestamp: number;
  camera: string;
  event_id: string;
  image: string;
};

type Incident = {
  id: string;
  reason: "unknown" | "expired" | "not_yet_valid" | "spoof";
  name: string | null;
  first_seen: number;
  last_seen: number;
  face: string | null;
  cameras: string[];
  events: string[];
  sightings: Sighting[];
};

const imageUrl = (incident: Incident, file: string) =>
  `${baseUrl}clips/unauthorized/${incident.id}/${file}`;

/** Black Star: incidents of unauthorized people with their tracking photos. */
export default function Security() {
  const { t, i18n } = useTranslation(["common"]);
  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });
  const {
    data: incidents,
    mutate,
    isLoading,
  } = useSWR<Incident[]>("unauthorized/incidents?limit=100", {
    refreshInterval: 10000,
  });
  const [searchParams, setSearchParams] = useSearchParams();

  useEffect(() => {
    document.title = t("security.documentTitle");
  }, [t]);

  const selectedId = searchParams.get("incident") ?? incidents?.[0]?.id;
  const selected = useMemo(
    () => incidents?.find((i) => i.id === selectedId) ?? incidents?.[0],
    [incidents, selectedId],
  );

  // the list already has the data; this request puts the opened incident in the
  // audit log
  useSWR(selected ? `unauthorized/incidents/${selected.id}` : null, {
    revalidateOnFocus: false,
  });

  const formatTime = useCallback(
    (ts: number, withDate = false) =>
      new Date(ts * 1000).toLocaleString(i18n.language, {
        ...(withDate ? { month: "short", day: "numeric" } : {}),
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      }),
    [i18n.language],
  );

  const title = useCallback(
    (incident: Incident) =>
      incident.reason === "unknown"
        ? t("security.unknownPerson")
        : t(`security.reasonTitle.${incident.reason}`, {
            name: incident.name ?? "",
          }),
    [t],
  );

  const deleteIncident = useCallback(
    async (incident: Incident) => {
      try {
        await axios.delete(`unauthorized/incidents/${incident.id}`);
        toast.success(t("security.deleted"), { position: "top-center" });
        setSearchParams({});
        mutate();
      } catch {
        toast.error(t("security.deleteFailed"), { position: "top-center" });
      }
    },
    [mutate, setSearchParams, t],
  );

  const sightings = useMemo(
    () => [...(selected?.sightings ?? [])].reverse(),
    [selected],
  );

  if (isLoading) {
    return <ActivityIndicator className="absolute left-1/2 top-1/2" />;
  }

  return (
    <div className="flex size-full flex-col gap-3 p-3 md:flex-row">
      <Toaster />

      <aside className="scrollbar-container flex shrink-0 flex-col gap-2 overflow-y-auto md:w-72">
        <div className="flex items-center gap-2 px-1 pb-1">
          <LuShieldAlert className="size-5 text-primary" />
          <h2 className="text-lg font-semibold text-primary">
            {t("security.title")}
          </h2>
        </div>

        {!incidents?.length && (
          <div className="rounded-lg border border-secondary-highlight p-4 text-sm text-muted-foreground">
            {config?.face_recognition.unauthorized_alerts?.enabled
              ? t("security.empty")
              : t("security.disabled")}
          </div>
        )}

        {incidents?.map((incident) => (
          <button
            key={incident.id}
            type="button"
            onClick={() => setSearchParams({ incident: incident.id })}
            className={cn(
              "flex gap-3 rounded-lg border p-2 text-left transition-colors",
              incident.id === selected?.id
                ? "border-selected bg-secondary"
                : "border-secondary-highlight hover:bg-secondary/60",
            )}
          >
            {incident.face ? (
              <img
                src={imageUrl(incident, incident.face)}
                alt=""
                className="size-12 shrink-0 rounded-md object-cover"
              />
            ) : (
              <LuUserX className="size-12 shrink-0 rounded-md bg-secondary p-3" />
            )}
            <div className="min-w-0">
              <div className="truncate text-sm font-medium text-primary">
                {title(incident)}
              </div>
              <div className="text-xs text-muted-foreground">
                {formatTime(incident.last_seen, true)}
              </div>
              <div className="text-xs text-muted-foreground">
                {t("security.summary", {
                  cameras: incident.cameras.length,
                  photos: incident.sightings.length,
                })}
              </div>
            </div>
          </button>
        ))}
      </aside>

      {selected && (
        <section className="scrollbar-container flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-lg border border-secondary-highlight p-4">
          <header className="flex flex-wrap items-start gap-4">
            {selected.face && (
              <img
                src={imageUrl(selected, selected.face)}
                alt=""
                className="size-24 rounded-lg object-cover"
              />
            )}
            <div className="min-w-0 flex-1">
              <h3 className="text-xl font-semibold text-primary">
                {title(selected)}
              </h3>
              <p className="text-sm text-muted-foreground">
                {t(`security.reason.${selected.reason}`, {
                  name: selected.name ?? "",
                })}
              </p>
              <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
                <dt className="text-muted-foreground">
                  {t("security.firstSeen")}
                </dt>
                <dd className="text-primary">
                  {formatTime(selected.first_seen, true)}
                </dd>
                <dt className="text-muted-foreground">
                  {t("security.lastSeen")}
                </dt>
                <dd className="text-primary">
                  {formatTime(selected.last_seen, true)}
                </dd>
                <dt className="text-muted-foreground">
                  {t("security.cameras")}
                </dt>
                <dd className="capitalize text-primary">
                  {selected.cameras
                    .map((c) => resolveCameraName(config, c))
                    .join(" → ")}
                </dd>
              </dl>
              <div className="mt-2 flex flex-wrap gap-2 text-sm">
                {selected.events.map((eventId, i) => (
                  <Link
                    key={eventId}
                    to={`/explore?event_id=${eventId}`}
                    className="text-primary underline-offset-4 hover:underline"
                  >
                    {t("security.openEvent", { number: i + 1 })}
                  </Link>
                ))}
              </div>
            </div>
            <Button
              variant="destructive"
              size="sm"
              onClick={() => deleteIncident(selected)}
            >
              <LuTrash2 className="mr-1.5 size-4" />
              {t("security.delete")}
            </Button>
          </header>

          <div>
            <h4 className="mb-2 text-sm font-semibold text-primary">
              {t("security.trackingPhotos", { count: sightings.length })}
            </h4>
            {sightings.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                {t("security.noPhotos")}
              </p>
            ) : (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {sightings.map((s) => (
                  <a
                    key={s.image}
                    href={imageUrl(selected, s.image)}
                    target="_blank"
                    rel="noreferrer"
                    className="group overflow-hidden rounded-lg border border-secondary-highlight"
                  >
                    <img
                      src={imageUrl(selected, s.image)}
                      alt=""
                      loading="lazy"
                      className="aspect-video w-full object-cover transition-opacity group-hover:opacity-90"
                    />
                    <div className="flex justify-between gap-2 px-2 py-1.5 text-xs">
                      <span className="capitalize text-primary">
                        {resolveCameraName(config, s.camera)}
                      </span>
                      <span className="text-muted-foreground">
                        {formatTime(s.timestamp)}
                      </span>
                    </div>
                  </a>
                ))}
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
