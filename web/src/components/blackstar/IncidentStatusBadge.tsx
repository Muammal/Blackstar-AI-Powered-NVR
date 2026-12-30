import { useTranslation } from "react-i18next";
import { LuBookmark } from "react-icons/lu";
import { cn } from "@/lib/utils";
import { IncidentHandling } from "@/types/incident";

const COLORS = {
  new: "bg-destructive text-white",
  seenAgain: "bg-destructive text-white",
  in_progress: "bg-selected text-white",
  handled: "bg-secondary-highlight text-primary",
};

type IncidentStatusBadgeProps = {
  handling: IncidentHandling;
};

export default function IncidentStatusBadge({
  handling,
}: IncidentStatusBadgeProps) {
  const { t } = useTranslation(["common"]);
  const status = handling.seen_again ? "seenAgain" : handling.status;

  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        className={cn(
          "rounded-full px-2 py-0.5 text-xs font-medium",
          COLORS[status],
        )}
      >
        {t(`security.status.${status}`)}
      </span>
      {handling.keep && (
        <LuBookmark
          className="size-4 fill-current text-primary"
          aria-label={t("security.keep.kept")}
        />
      )}
    </span>
  );
}
