import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import axios from "axios";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { LuPlus } from "react-icons/lu";
import { CameraNameLabel } from "@/components/camera/FriendlyNameLabel";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { FrigateConfig } from "@/types/frigateConfig";
import { groupCameras, orderedCameras } from "@/utils/cameraGroups";

type GroupCamerasDialogProps = {
  group: string;
  open: boolean;
  camerasBefore?: string[];
  onClose: () => void;
  onAddNew: () => void;
};

/** Pick which cameras a group shows, or start the wizard for a new one. */
export default function GroupCamerasDialog({
  group,
  open,
  camerasBefore,
  onClose,
  onAddNew,
}: GroupCamerasDialogProps) {
  const { t } = useTranslation(["views/live", "common"]);
  const { data: config, mutate: updateConfig } =
    useSWR<FrigateConfig>("config");
  const [selected, setSelected] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const cameras = useMemo(() => orderedCameras(config), [config]);

  // load the group's cameras each time the dialog opens from closed
  const wasOpen = useRef(false);
  useEffect(() => {
    if (open && !wasOpen.current && !camerasBefore) {
      setSelected(groupCameras(config, group));
    }
    wasOpen.current = open;
  }, [open, config, group, camerasBefore]);

  // switch on cameras the wizard just created
  useEffect(() => {
    if (!camerasBefore) {
      return;
    }
    const added = cameras.filter((camera) => !camerasBefore.includes(camera));
    if (added.length) {
      setSelected((prev) => [
        ...prev,
        ...added.filter((camera) => !prev.includes(camera)),
      ]);
    }
  }, [cameras, camerasBefore]);

  const save = useCallback(() => {
    setSaving(true);
    axios
      .put("config/set", {
        requires_restart: 0,
        config_data: { camera_groups: { [group]: { cameras: selected } } },
      })
      .then(() => {
        toast.success(
          t("addCameras.saved", { group: group.replaceAll("_", " ") }),
          {
            position: "top-center",
          },
        );
        updateConfig();
        onClose();
      })
      .catch((error) => {
        const errorMessage =
          error.response?.data?.message ||
          error.response?.data?.detail ||
          "Unknown error";
        toast.error(
          t("toast.save.error.title", { errorMessage, ns: "common" }),
          { position: "top-center" },
        );
      })
      .finally(() => setSaving(false));
  }, [group, selected, t, updateConfig, onClose]);

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>
            {t("addCameras.title", { group: group.replaceAll("_", " ") })}
          </DialogTitle>
          <DialogDescription>{t("addCameras.description")}</DialogDescription>
        </DialogHeader>
        <div className="scrollbar-container -mx-1 max-h-[45dvh] space-y-1 overflow-y-auto px-1">
          {cameras.length == 0 && (
            <p className="py-2 text-sm text-muted-foreground">
              {t("addCameras.none")}
            </p>
          )}
          {cameras.map((camera) => {
            const id = `group-camera-${camera}`;
            const enabled = config?.cameras[camera]?.enabled !== false;
            return (
              <div
                key={camera}
                className="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 hover:bg-secondary/50"
              >
                <div className="flex min-w-0 flex-col">
                  <CameraNameLabel
                    htmlFor={id}
                    camera={camera}
                    className="cursor-pointer truncate text-primary smart-capitalize"
                  />
                  {!enabled && (
                    <span className="text-xs text-muted-foreground">
                      {t("addCameras.disabled")}
                    </span>
                  )}
                </div>
                <Switch
                  id={id}
                  checked={selected.includes(camera)}
                  onCheckedChange={(checked) =>
                    setSelected((prev) =>
                      checked
                        ? [...prev, camera]
                        : prev.filter((c) => c !== camera),
                    )
                  }
                />
              </div>
            );
          })}
        </div>
        <Button
          variant="outline"
          className="w-full justify-center gap-2"
          onClick={onAddNew}
        >
          <LuPlus className="size-4" />
          {t("addCameras.newCamera")}
        </Button>
        <DialogFooter className="gap-2">
          <Button onClick={onClose}>
            {t("button.cancel", { ns: "common" })}
          </Button>
          <Button variant="select" disabled={saving} onClick={save}>
            {saving ? (
              <div className="flex items-center gap-2">
                <ActivityIndicator className="size-4" />
                {t("button.saving", { ns: "common" })}
              </div>
            ) : (
              t("button.save", { ns: "common" })
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
