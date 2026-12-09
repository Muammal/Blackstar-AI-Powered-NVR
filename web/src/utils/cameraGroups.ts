import { FrigateConfig } from "@/types/frigateConfig";

/** Cameras in the order the UI shows them. */
export function orderedCameras(config: FrigateConfig | undefined): string[] {
  return Object.keys(config?.cameras ?? {}).sort(
    (a, b) =>
      (config?.cameras[a]?.ui?.order ?? 0) -
      (config?.cameras[b]?.ui?.order ?? 0),
  );
}

export function groupCameras(
  config: FrigateConfig | undefined,
  group: string,
): string[] {
  const cameras = config?.camera_groups[group]?.cameras ?? [];
  return typeof cameras === "string" ? [cameras] : [...cameras];
}
