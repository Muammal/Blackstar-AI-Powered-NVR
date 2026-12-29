import { describe, expect, it } from "vitest";
import readme from "../../../README.md?raw";
import technical from "../../../docs/TECHNICAL.md?raw";
import notices from "../../../THIRD_PARTY_NOTICES.md?raw";
import licence from "../../../LICENSE?raw";
import {
  LICENCE_SLUG,
  NOTICES_SLUG,
  TECHNICAL_SLUG,
  buildDocs,
  headings,
  resolveDocLink,
  searchDocs,
  slugify,
} from "./docs";

describe("slugify", () => {
  it("matches GitHub's anchors", () => {
    expect(slugify("Face Library, access periods and alerts")).toBe(
      "face-library-access-periods-and-alerts",
    );
    expect(slugify("Operations: updates, backup, logs")).toBe(
      "operations-updates-backup-logs",
    );
    expect(slugify("1. Build the image (build machine)")).toBe(
      "1-build-the-image-build-machine",
    );
    expect(slugify("Under `face_recognition:`")).toBe("under-face_recognition");
  });
});

describe("headings", () => {
  it("ignores comment lines inside code fences", () => {
    const md = "## Real\n```sh\n# not a heading\n```\n### Also real";
    expect(headings(md).map((h) => h.text)).toEqual(["Real", "Also real"]);
  });
});

describe("buildDocs with the shipped documents", () => {
  const docs = buildDocs(readme, technical, notices, licence);

  it("makes one page per README section plus the reference pages", () => {
    const slugs = docs.pages.map((p) => p.slug);
    expect(docs.title).toBe("Black Star NVR");
    expect(slugs[0]).toBe("overview");
    expect(slugs).toContain("adding-cameras");
    expect(slugs).toContain(TECHNICAL_SLUG);
    expect(slugs).toContain(NOTICES_SLUG);
    expect(slugs).toContain(LICENCE_SLUG);
    expect(slugs).not.toContain("contents");
    expect(new Set(slugs).size).toBe(slugs.length);
  });

  it("drops raw HTML and code-block comments do not become pages", () => {
    for (const page of docs.pages) {
      expect(page.body).not.toMatch(/<p align/);
    }
    expect(docs.pages.map((p) => p.title)).not.toContain("web UI");
  });

  it("resolves every link in the README and notices", () => {
    const links = [...`${readme}\n${notices}`.matchAll(/\]\(([^)\s]+)\)/g)]
      .map((m) => m[1])
      .filter((href) => !/\.(png|jpe?g|svg)$/i.test(href));

    expect(links.length).toBeGreaterThan(3);
    for (const href of links) {
      expect(resolveDocLink(href, docs.anchors), href).not.toEqual({
        kind: "none",
      });
    }
  });

  it("resolves every link in the technical documentation", () => {
    const links = [...technical.matchAll(/\]\(([^)\s]+)\)/g)].map((m) => m[1]);

    expect(links.length).toBeGreaterThan(3);
    for (const href of links) {
      const link = resolveDocLink(href, docs.anchors);
      expect(link, href).not.toEqual({ kind: "none" });

      // its own "#" links must stay on its page, not land on a README heading
      if (href.startsWith("#")) {
        expect(link, href).toMatchObject({ page: TECHNICAL_SLUG });
      }
    }

    expect(resolveDocLink("../README.md#audit-log", docs.anchors)).toEqual({
      kind: "page",
      page: "operations-updates-backup-logs",
      section: "audit-log",
    });
  });

  it("finds the page that holds a sub-heading", () => {
    expect(resolveDocLink("#choosing-a-face-model", docs.anchors)).toEqual({
      kind: "page",
      page: "face-library-access-periods-and-alerts",
      section: "choosing-a-face-model",
    });
  });

  it("counts search matches per page", () => {
    const hits = searchDocs(docs.pages, "AuraFace");
    expect(hits.get("face-library-access-periods-and-alerts")).toBeGreaterThan(
      1,
    );
    expect(searchDocs(docs.pages, "   ").size).toBe(0);
  });
});
