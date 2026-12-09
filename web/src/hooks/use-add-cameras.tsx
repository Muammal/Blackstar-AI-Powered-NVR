import { useCallback, useState } from "react";
import useSWR from "swr";
import CameraWizardDialog from "@/components/settings/CameraWizardDialog";
import GroupCamerasDialog from "@/components/blackstar/GroupCamerasDialog";
import { useIsAdmin } from "@/hooks/use-is-admin";
import { FrigateConfig } from "@/types/frigateConfig";
import { orderedCameras } from "@/utils/cameraGroups";

/**
 * Black Star: one place to add cameras. On "All cameras" it opens the new-camera
 * wizard; in a camera group it opens a picker of existing cameras that can also
 * start the wizard, and a camera created there is switched on for the group.
 * Renders nothing for non-admin users (only admins can change cameras).
 */
export function useAddCameras(cameraGroup: string | undefined) {
  const isAdmin = useIsAdmin();
  const { data: config } = useSWR<FrigateConfig>("config");
  const [mode, setMode] = useState<"closed" | "picker" | "wizard">("closed");
  // cameras that existed when the wizard opened from the picker; anything new
  // afterwards was just added and is switched on for the group
  const [camerasBefore, setCamerasBefore] = useState<string[]>();

  const isGroup = !!cameraGroup && cameraGroup !== "default";

  const open = useCallback(() => {
    setCamerasBefore(undefined);
    setMode(isGroup ? "picker" : "wizard");
  }, [isGroup]);

  const dialogs = isAdmin ? (
    <>
      <CameraWizardDialog
        open={mode == "wizard"}
        onClose={() => setMode(camerasBefore ? "picker" : "closed")}
      />
      {isGroup && (
        <GroupCamerasDialog
          group={cameraGroup}
          open={mode == "picker"}
          camerasBefore={camerasBefore}
          onClose={() => setMode("closed")}
          onAddNew={() => {
            setCamerasBefore(orderedCameras(config));
            setMode("wizard");
          }}
        />
      )}
    </>
  ) : null;

  return { canAdd: isAdmin, isGroup, open, dialogs };
}
