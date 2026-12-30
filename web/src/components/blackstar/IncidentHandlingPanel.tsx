import { useCallback, useContext, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import axios from "axios";
import { toast } from "sonner";
import { LuBookmark, LuCheck, LuHand, LuRotateCcw } from "react-icons/lu";
import IncidentStatusBadge from "@/components/blackstar/IncidentStatusBadge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import { AuthContext } from "@/context/auth-context";
import { useIsAdmin } from "@/hooks/use-is-admin";
import {
  Incident,
  INCIDENT_OUTCOMES,
  IncidentLogEntry,
  IncidentOutcome,
  IncidentStatus,
} from "@/types/incident";

const MAX_NOTE = 2000;

type IncidentHandlingPanelProps = {
  incident: Incident;
  /** days after which an incident is deleted, unless it is kept */
  retainDays?: number;
  formatTime: (timestamp: number, withDate?: boolean) => string;
  onChange: (incident: Incident) => void;
};

/** Black Star: who deals with an incident, how it ended, and notes. */
export default function IncidentHandlingPanel({
  incident,
  retainDays,
  formatTime,
  onChange,
}: IncidentHandlingPanelProps) {
  const { t, i18n } = useTranslation(["common"]);
  const isAdmin = useIsAdmin();
  const { auth } = useContext(AuthContext);
  const fieldId = useId();
  const { handling } = incident;

  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [closing, setClosing] = useState(false);
  const [outcome, setOutcome] = useState<IncidentOutcome>();
  const [closingNote, setClosingNote] = useState("");

  const send = useCallback(
    async (method: "put" | "post", path: string, body: object) => {
      setBusy(true);
      try {
        const { data } = await axios[method]<Incident>(
          `unauthorized/incidents/${incident.id}/${path}`,
          body,
        );
        onChange(data);
        return true;
      } catch {
        toast.error(t("security.changeFailed"), { position: "top-center" });
        return false;
      } finally {
        setBusy(false);
      }
    },
    [incident.id, onChange, t],
  );

  const setStatus = (status: IncidentStatus) =>
    send("put", "status", { status });

  const close = async () => {
    const text = closingNote.trim();
    const body = { status: "handled", outcome, ...(text && { note: text }) };
    if (await send("put", "status", body)) {
      setClosing(false);
    }
  };

  const addNote = async () => {
    if (await send("post", "notes", { text: note.trim() })) {
      setNote("");
    }
  };

  const userName = (user: string | null) =>
    !user || user === "anonymous" ? t("audit.internal") : user;

  const describe = (entry: IncidentLogEntry) => {
    switch (entry.action) {
      case "note":
        return t("security.log.note");
      case "keep":
        return t(entry.keep ? "security.log.keep" : "security.log.release");
      case "status":
        return entry.outcome
          ? `${t("security.log.handled")}: ${t(`security.outcome.${entry.outcome}`)}`
          : t(`security.log.${entry.status}`);
    }
  };

  const isMine = handling.user === auth.user?.username;
  const deletedOn =
    retainDays !== undefined &&
    new Date(
      (incident.last_seen + retainDays * 86400) * 1000,
    ).toLocaleDateString(i18n.language, {
      day: "numeric",
      month: "long",
      year: "numeric",
    });

  return (
    <div className="flex flex-col gap-4 rounded-lg bg-secondary/50 p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <IncidentStatusBadge handling={handling} />
        <p className="min-w-0 flex-1 basis-48 text-sm text-primary">
          {handling.status === "new" && t("security.nobody")}
          {handling.status === "in_progress" &&
            t("security.inProgressBy", {
              user: userName(handling.user),
              time: formatTime(handling.updated ?? 0, true),
            })}
          {handling.status === "handled" &&
            t("security.handledBy", {
              outcome: t(`security.outcome.${handling.outcome}`),
              user: userName(handling.user),
              time: formatTime(handling.updated ?? 0, true),
            })}
        </p>
        <div className="flex flex-wrap gap-2">
          {handling.status === "handled" ? (
            <Button
              size="sm"
              disabled={busy}
              onClick={() => setStatus("in_progress")}
            >
              <LuRotateCcw className="mr-1.5 size-4" />
              {t("security.reopen")}
            </Button>
          ) : (
            <>
              {!(handling.status === "in_progress" && isMine) && (
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => setStatus("in_progress")}
                >
                  <LuHand className="mr-1.5 size-4" />
                  {t(
                    handling.status === "new"
                      ? "security.take"
                      : "security.takeOver",
                  )}
                </Button>
              )}
              <Button
                size="sm"
                variant="select"
                disabled={busy}
                onClick={() => {
                  setOutcome(undefined);
                  setClosingNote("");
                  setClosing(true);
                }}
              >
                <LuCheck className="mr-1.5 size-4" />
                {t("security.close")}
              </Button>
            </>
          )}
        </div>
      </div>

      {handling.seen_again && (
        <p className="text-sm text-danger">
          {t("security.seenAgain", {
            time: formatTime(incident.last_seen, true),
          })}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <p className="min-w-0 flex-1 basis-48 text-muted-foreground">
          {handling.keep
            ? t("security.keep.description")
            : deletedOn && t("security.keep.deletedOn", { date: deletedOn })}
        </p>
        {(!handling.keep || isAdmin) && (
          <Button
            size="sm"
            disabled={busy}
            onClick={() => send("put", "keep", { keep: !handling.keep })}
          >
            <LuBookmark className="mr-1.5 size-4" />
            {t(handling.keep ? "security.keep.release" : "security.keep.keep")}
          </Button>
        )}
      </div>

      {handling.log.length > 0 && (
        <ol className="flex flex-col gap-3 border-l-2 border-secondary-highlight pl-4">
          {handling.log.map((entry, i) => (
            <li key={i} className="text-sm">
              <div className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                <span className="font-medium text-primary">
                  {userName(entry.user)}
                </span>
                <span>{describe(entry)}</span>
                <span>{formatTime(entry.time, true)}</span>
              </div>
              {"text" in entry && entry.text && (
                <p
                  dir="auto"
                  className="mt-0.5 whitespace-pre-wrap break-words text-left text-primary"
                >
                  {entry.text}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}

      <div className="flex flex-col gap-2">
        <Label htmlFor={`${fieldId}-note`}>{t("security.note.label")}</Label>
        <Textarea
          id={`${fieldId}-note`}
          dir="auto"
          className="text-md min-h-16 md:text-sm"
          maxLength={MAX_NOTE}
          placeholder={t("security.note.placeholder")}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs text-muted-foreground">
            {t("security.note.permanent")}
          </p>
          <Button
            size="sm"
            className="shrink-0"
            disabled={busy || !note.trim()}
            onClick={addNote}
          >
            {t("security.note.add")}
          </Button>
        </div>
      </div>

      <Dialog open={closing} onOpenChange={setClosing}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("security.close")}</DialogTitle>
            <DialogDescription>
              {t("security.closeDescription")}
            </DialogDescription>
          </DialogHeader>
          <RadioGroup
            className="gap-3"
            aria-label={t("security.closeDescription")}
            value={outcome ?? ""}
            onValueChange={(value) => setOutcome(value as IncidentOutcome)}
          >
            {INCIDENT_OUTCOMES.map((value) => (
              <div key={value} className="flex items-start gap-3">
                <RadioGroupItem
                  value={value}
                  id={`${fieldId}-${value}`}
                  className="mt-0.5 shrink-0"
                />
                <Label
                  htmlFor={`${fieldId}-${value}`}
                  className="cursor-pointer font-normal leading-snug text-primary"
                >
                  <span className="font-medium">
                    {t(`security.outcome.${value}`)}
                  </span>
                  <span className="block text-muted-foreground">
                    {t(`security.outcomeHint.${value}`)}
                  </span>
                </Label>
              </div>
            ))}
          </RadioGroup>
          <div className="flex flex-col gap-2">
            <Label htmlFor={`${fieldId}-closing-note`}>
              {t("security.note.optional")}
            </Label>
            <Textarea
              id={`${fieldId}-closing-note`}
              dir="auto"
              className="text-md md:text-sm"
              maxLength={MAX_NOTE}
              value={closingNote}
              onChange={(e) => setClosingNote(e.target.value)}
            />
          </div>
          <DialogFooter className="gap-2 sm:gap-0">
            <Button onClick={() => setClosing(false)}>
              {t("button.cancel")}
            </Button>
            <Button
              variant="select"
              disabled={busy || !outcome}
              onClick={close}
            >
              {t("security.close")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
