import { useTranslation } from "react-i18next";
import { LuPlus } from "react-icons/lu";
import { useAddCameras } from "@/hooks/use-add-cameras";
import { cn } from "@/lib/utils";

type AddCameraTileProps = {
  cameraGroup: string | undefined;
  className?: string;
};

/** A "+" tile at the end of the live camera grid. */
export function AddCameraTile({ cameraGroup, className }: AddCameraTileProps) {
  const { t } = useTranslation(["views/live"]);
  const { canAdd, isGroup, open, dialogs } = useAddCameras(cameraGroup);

  if (!canAdd) {
    return null;
  }

  const label = isGroup ? t("addCameras.group") : t("addCameras.camera");

  return (
    <>
      {dialogs}
      <button
        type="button"
        aria-label={label}
        onClick={open}
        className={cn(
          "flex aspect-video flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-secondary-highlight text-muted-foreground transition-colors hover:border-primary-variant hover:bg-secondary/40 hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:rounded-2xl",
          className,
        )}
      >
        <LuPlus className="size-8" />
        <span className="text-sm">{label}</span>
      </button>
    </>
  );
}
