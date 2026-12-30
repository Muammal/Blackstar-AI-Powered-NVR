import { describe, expect, it } from "vitest";
import type { TFunction } from "i18next";
import en from "../../public/locales/en/views/settings.json";
import { go2rtcSource, probeErrorText, withSecureUrl } from "./cameraProbe";
import { maskUri } from "./cameraUtil";

const t = ((key: string) => key) as unknown as TFunction;

describe("probeErrorText", () => {
  it("names a refused login", () => {
    for (const stderr of [
      ["method DESCRIBE failed: 401 Unauthorized", "authorization failed"],
      "Server returned 401 Unauthorized",
    ]) {
      expect(probeErrorText(t, { stderr })).toBe(
        "cameraWizard.commonErrors.unauthorized",
      );
    }
    expect(en.cameraWizard.commonErrors.unauthorized).toBeTruthy();
  });

  it("passes other errors through", () => {
    expect(probeErrorText(t, { stderr: ["a", "b"] })).toBe("a\nb");
    expect(probeErrorText(t, { stderr: [] })).toBe("Unable to probe stream");
    expect(probeErrorText(t, undefined)).toBe("Unable to probe stream");
  });
});

describe("withSecureUrl", () => {
  const stream = { id: "1", url: "rtsp://10.0.0.1/a", roles: [] };

  it("switches only when the camera needs it", () => {
    expect(withSecureUrl(stream)).toBe(stream);
    expect(withSecureUrl(stream, "rtsps://10.0.0.1:554/a")).toEqual({
      ...stream,
      url: "rtsps://10.0.0.1:554/a",
    });
  });
});

describe("go2rtcSource", () => {
  it("skips the certificate check for host names only", () => {
    for (const [url, expected] of [
      ["rtsp://a:b@cam.lan:554/1", "rtsp://a:b@cam.lan:554/1"],
      ["rtsps://a:b@10.0.0.1:554/1", "rtsps://a:b@10.0.0.1:554/1"],
      ["rtsps://10.0.0.1", "rtsps://10.0.0.1"],
      ["rtsps://a:b@cam.lan:554/1", "rtspx://a:b@cam.lan:554/1"],
      ["rtsps://a:b@10.0.0.1.lan/1", "rtspx://a:b@10.0.0.1.lan/1"],
      ["rtsps://a:1.2.3.4@x@cam:554/1", "rtspx://a:1.2.3.4@x@cam:554/1"],
      ["rtsps://[fe80::1]:554/1", "rtspx://[fe80::1]:554/1"],
      ["http://cam/flv", "http://cam/flv"],
      [
        "rtsp://a:p@s/1?#%2F@10.0.0.1/x?c=1",
        "rtsp://a:p@s%2F1%3F%23%2F@10.0.0.1/x?c=1",
      ],
      ["rtsp://10.0.0.1:554/x?c=1", "rtsp://10.0.0.1:554/x?c=1"],
    ]) {
      expect(go2rtcSource(url)).toBe(expected);
    }
    expect(go2rtcSource("rtsps://cam:554/1", true)).toBe(
      "ffmpeg:rtsps://cam:554/1",
    );
  });
});

describe("maskUri", () => {
  it("hides the password of encrypted addresses too", () => {
    for (const scheme of ["rtsp", "rtsps", "rtspx"]) {
      expect(maskUri(`${scheme}://admin:se@cret@10.0.0.1:554/1`)).toBe(
        `${scheme}://admin:****@10.0.0.1:554/1`,
      );
    }
    expect(maskUri("rtsps://:secret@10.0.0.1/1")).toBe(
      "rtsps://:****@10.0.0.1/1",
    );
  });
});
