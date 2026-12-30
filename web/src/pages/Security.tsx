import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import useSWR from "swr";
import axios from "axios";
import { toast } from "sonner";
import { LuArrowLeft, LuShieldAlert, LuTrash2, LuUserX } from "react-icons/lu";
import { isMobile } from "react-device-detect";
import { baseUrl } from "@/api/baseUrl";
import IncidentHandlingPanel from "@/components/blackstar/IncidentHandlingPanel";
import IncidentStatusBadge from "@/components/blackstar/IncidentStatusBadge";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button, buttonVariants } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { useIsAdmin } from "@/hooks/use-is-admin";
import { FrigateConfig } from "@/types/frigateConfig";
import { Incident } from "@/types/incident";
import { cn } from "@/lib/utils";

const VIEWS = ["open", "handled", "kept", "all"] as const;
type View = (typeof VIEWS)[number];

const imageUrl = (incident: Incident, file: string) =>
  `${baseUrl}clips/unauthorized/${incident.id}/${file}`;

/** Black Star: incidents of unauthorized people with their tracking photos. */
export default function Security() {
  const { t, i18n } = useTranslation(["common"]);
  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });
  const isAdmin = useIsAdmin();
  const [view, setView] = useState<View>("open");
  const {
    data: incidents,
    error,
    mutate,
    isLoading,
  } = useSWR<Incident[]>(
    `unauthorized/incidents?limit=100${view === "all" ? "" : `&view=${view}`}`,
    { refreshInterval: 10000 },
  );
  const [searchParams, setSearchParams] = useSearchParams();
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    document.title = t("security.documentTitle");
  }, [t]);

  // a phone shows the list or one incident, a wider screen both
  const openedId = searchParams.get("incident");
  const selectedId = openedId ?? (isMobile ? undefined : incidents?.[0]?.id);
  // An alert's link can point to an incident that is not in this list. The
  // request also puts the opened incident in the audit log.
  const {
    data: detail,
    error: detailError,
    mutate: mutateDetail,
  } = useSWR<Incident>(
    selectedId ? `unauthorized/incidents/${selectedId}` : null,
    { refreshInterval: 10000 },
  );
  const selected = useMemo(() => {
    if (detailError) {
      return undefined;
    }
    return detail ?? incidents?.find((i) => i.id === selectedId);
  }, [detail, detailError, incidents, selectedId]);

  const onChange = useCallback(
    (incident: Incident) => {
      // stay on this incident, even if it no longer belongs in the list
      setSearchParams({ incident: incident.id }, { replace: true });
      mutateDetail(incident, { revalidate: false });
      mutate();
    },
    [mutate, mutateDetail, setSearchParams],
  );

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
        setSearchParams({}, { replace: true });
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

  return (
    <div className="flex size-full flex-col gap-3 p-3 md:flex-row">
      <Toaster />

      <aside
        className={cn(
          "scrollbar-container flex min-h-0 flex-col gap-2 overflow-y-auto",
          isMobile ? "flex-1" : "shrink-0 md:w-72",
          isMobile && openedId && "hidden",
        )}
      >
        <div className="flex items-center gap-2 px-1 pb-1">
          <LuShieldAlert className="size-5 text-primary" />
          <h2 className="text-lg font-semibold text-primary">
            {t("security.title")}
          </h2>
        </div>

        <ToggleGroup
          type="single"
          className="grid grid-cols-4 gap-1 rounded-lg bg-secondary p-1"
          aria-label={t("security.view.label")}
          value={view}
          onValueChange={(value) => {
            if (value) {
              setView(value as View);
              setSearchParams({}, { replace: true });
            }
          }}
        >
          {VIEWS.map((value) => (
            <ToggleGroupItem
              key={value}
              value={value}
              className="h-8 min-w-0 px-1 text-xs data-[state=on]:bg-selected data-[state=on]:text-white"
            >
              {t(`security.view.${value}`)}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>

        {isLoading && <ActivityIndicator className="p-6" />}

        {error && !incidents && (
          <div className="rounded-lg border border-secondary-highlight p-4 text-sm text-danger">
            {t("security.listFailed")}
          </div>
        )}

        {incidents?.length === 0 && (
          <div className="rounded-lg border border-secondary-highlight p-4 text-sm text-muted-foreground">
            {config?.face_recognition.unauthorized_alerts?.enabled
              ? t(`security.empty.${view}`)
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
              incident.id === selectedId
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
              <div className="mt-1">
                <IncidentStatusBadge handling={incident.handling} />
              </div>
            </div>
          </button>
        ))}
      </aside>

      {isMobile && openedId && (
        <Button
          size="sm"
          variant="ghost"
          className="shrink-0 self-start"
          onClick={() => setSearchParams({}, { replace: true })}
        >
          <LuArrowLeft className="mr-1.5 size-4" />
          {t("security.backToList")}
        </Button>
      )}

      {openedId && detailError && (
        <div className="flex-1 p-4 text-sm text-muted-foreground">
          {t(
            detailError.response?.status === 403
              ? "security.noAccess"
              : detailError.response?.status === 404
                ? "security.gone"
                : "security.loadFailed",
          )}
        </div>
      )}

      {selected && (
        <section
          key={selected.id}
          className="scrollbar-container flex min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-lg border border-secondary-highlight p-4"
        >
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
            {isAdmin && !selected.handling.keep && (
              <Button size="sm" onClick={() => setConfirmDelete(true)}>
                <LuTrash2 className="mr-1.5 size-4" />
                {t("security.delete")}
              </Button>
            )}
          </header>

          <IncidentHandlingPanel
            incident={selected}
            retainDays={
              config?.face_recognition.unauthorized_alerts?.retain_days
            }
            formatTime={formatTime}
            onChange={onChange}
          />

          <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("security.delete")}</AlertDialogTitle>
                <AlertDialogDescription>
                  {t("security.deleteDescription")}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("button.cancel")}</AlertDialogCancel>
                <AlertDialogAction
                  className={buttonVariants({ variant: "destructive" })}
                  onClick={() => deleteIncident(selected)}
                >
                  {t("security.delete")}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>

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
