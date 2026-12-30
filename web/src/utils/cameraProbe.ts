import type { TFunction } from "i18next";
import type { FfprobeResponse, StreamConfig } from "@/types/cameraWizard";

/** Error of a failed stream test; a refused login is said in plain words. */
export function probeErrorText(
  t: TFunction,
  result?: Partial<FfprobeResponse>,
): string {
  const stderr = result?.stderr ?? "";
  const text = Array.isArray(stderr) ? stderr.join("\n") : stderr;

  if (/\b401\b|unauthorized/i.test(text)) {
    return t("cameraWizard.commonErrors.unauthorized", {
      ns: "views/settings",
    });
  }

  return text || "Unable to probe stream";
}

/** The stream with the encrypted address, if its camera turned out to need one. */
export function withSecureUrl(
  stream: StreamConfig,
  secureUrl?: string,
): StreamConfig {
  return secureUrl ? { ...stream, url: secureUrl } : stream;
}

/**
 * The stream address for go2rtc (live view). For rtsps:// it checks the
 * certificate unless the host is an IPv4 address, and cameras sign their own;
 * rtspx:// is its name for the same connection without that check. It also needs
 * "/", "?" and "#" in a password encoded, which the rest of the app does itself.
 */
export function go2rtcSource(streamUrl: string, useFfmpeg?: boolean): string {
  const url = streamUrl.replace(
    /^(rtsps?:\/\/[^:@/]*:)(.+)@/,
    (_, start: string, password: string) =>
      `${start}${password.replace(/[/?#]/g, encodeURIComponent)}@`,
  );

  if (useFfmpeg) {
    return `ffmpeg:${url}`;
  }

  const host = url.slice(url.lastIndexOf("@") + 1).replace("rtsps://", "");
  return url.startsWith("rtsps://") && !/^\d+(\.\d+){3}(?=[:/?]|$)/.test(host)
    ? url.replace("rtsps://", "rtspx://")
    : url;
}
