/**
 * Black Star: turns the repository's README, technical documentation,
 * third-party notices and licence
 * into the pages of the in-app Documentation view.
 *
 * The README is split at its level-2 headings, one page per section. Every
 * heading gets a GitHub-style slug so the README's own "#anchor" links keep
 * working inside the app.
 */

export type DocPage = {
  slug: string;
  title: string;
  /** Markdown without the page's own heading. */
  body: string;
  group: "guide" | "reference";
  /** false = plain text (the licence), shown as preformatted text. */
  markdown: boolean;
};

export type DocHeading = { level: number; text: string; slug: string };

export type Docs = {
  title: string;
  pages: DocPage[];
  /** heading or page slug -> slug of the page that contains it */
  anchors: Record<string, string>;
};

export const TECHNICAL_SLUG = "technical-documentation";
export const NOTICES_SLUG = "third-party-notices";
export const LICENCE_SLUG = "licence-text";

/** Repository files the README links to, mapped to their pages. */
export const FILE_PAGES: Record<string, string> = {
  "README.md": "overview",
  "docs/TECHNICAL.md": TECHNICAL_SLUG,
  "THIRD_PARTY_NOTICES.md": NOTICES_SLUG,
  LICENSE: LICENCE_SLUG,
};

/** Heading text as shown, without inline markdown. */
export function plainHeading(text: string): string {
  return (
    text
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/[`*]/g, "")
      // emphasis underscores only; keep the ones inside names like face_recognition
      .replace(/(?<!\w)_|_(?!\w)/g, "")
      .trim()
  );
}

/** GitHub's anchor slug: lower case, punctuation dropped, spaces to dashes. */
export function slugify(text: string): string {
  return plainHeading(text)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .replace(/\s/g, "-");
}

const FENCE = /^\s*(```|~~~)/;

/** Headings outside code fences ("# comment" lines in shell blocks are not headings). */
export function headings(markdown: string): DocHeading[] {
  const found: DocHeading[] = [];
  let inFence = false;

  for (const line of markdown.split("\n")) {
    if (FENCE.test(line)) {
      inFence = !inFence;
      continue;
    }

    const match = !inFence && /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line);

    if (match) {
      found.push({
        level: match[1].length,
        text: plainHeading(match[2]),
        slug: slugify(match[2]),
      });
    }
  }

  return found;
}

/** Split markdown at level-2 headings that are outside code fences. */
function splitSections(
  markdown: string,
): { heading: string | null; lines: string[] }[] {
  const sections: { heading: string | null; lines: string[] }[] = [
    { heading: null, lines: [] },
  ];
  let inFence = false;

  for (const line of markdown.replace(/\r\n/g, "\n").split("\n")) {
    if (FENCE.test(line)) {
      inFence = !inFence;
    }

    const h2 = !inFence && /^##\s+(.+?)\s*$/.exec(line);

    if (h2) {
      sections.push({ heading: h2[1], lines: [] });
    } else {
      sections[sections.length - 1].lines.push(line);
    }
  }

  return sections;
}

/** Remove raw HTML blocks (the README's logo) and trailing rules. */
function tidy(lines: string[]): string {
  return lines
    .join("\n")
    .replace(/<p[^>]*>[\s\S]*?<\/p>/g, "")
    .replace(/(\n\s*---\s*)+\s*$/, "")
    .trim();
}

export function buildDocs(
  readme: string,
  technical: string,
  notices: string,
  licence: string,
): Docs {
  const [intro, ...sections] = splitSections(readme);
  const titleLine = intro.lines.find((l) => /^#\s+/.test(l));
  const title = titleLine ? plainHeading(titleLine.replace(/^#\s+/, "")) : "";

  const pages: DocPage[] = [
    {
      slug: "overview",
      title: "Overview",
      body: tidy(intro.lines.filter((l) => l !== titleLine)),
      group: "guide",
      markdown: true,
    },
  ];

  for (const section of sections) {
    const slug = slugify(section.heading ?? "");

    if (slug === "contents") {
      continue; // the sidebar replaces the README's table of contents
    }

    pages.push({
      slug,
      title: plainHeading(section.heading ?? ""),
      body: tidy(section.lines),
      group: "guide",
      markdown: true,
    });
  }

  const technicalLines = technical.replace(/\r\n/g, "\n").split("\n");
  const technicalTitle = technicalLines.find((l) => /^#\s+/.test(l));
  pages.push({
    slug: TECHNICAL_SLUG,
    title: "Technical documentation",
    body: tidy(technicalLines.filter((l) => l !== technicalTitle)),
    group: "reference",
    markdown: true,
  });

  const noticeLines = notices.replace(/\r\n/g, "\n").split("\n");
  const noticeTitle = noticeLines.find((l) => /^#\s+/.test(l));
  pages.push({
    slug: NOTICES_SLUG,
    title: noticeTitle
      ? plainHeading(noticeTitle.replace(/^#\s+/, ""))
      : "Third-Party Notices",
    body: tidy(noticeLines.filter((l) => l !== noticeTitle)),
    group: "reference",
    markdown: true,
  });

  pages.push({
    slug: LICENCE_SLUG,
    title: "Licence text",
    body: licence.replace(/\r\n/g, "\n").trim(),
    group: "reference",
    markdown: false,
  });

  const anchors: Record<string, string> = {};

  for (const page of pages) {
    anchors[page.slug] ??= page.slug;

    if (page.markdown) {
      for (const heading of headings(page.body)) {
        anchors[heading.slug] ??= page.slug;
      }
    }
  }

  return { title, pages, anchors };
}

/** Pages whose title or text contains the query, with the number of matches. */
export function searchDocs(
  pages: DocPage[],
  query: string,
): Map<string, number> {
  const hits = new Map<string, number>();
  const needle = query.trim().toLowerCase();

  if (!needle) {
    return hits;
  }

  for (const page of pages) {
    const haystack = `${page.title}\n${page.body}`.toLowerCase();
    let count = 0;
    let at = haystack.indexOf(needle);

    while (at !== -1) {
      count++;
      at = haystack.indexOf(needle, at + needle.length);
    }

    if (count) {
      hits.set(page.slug, count);
    }
  }

  return hits;
}

/**
 * Where a link in the documentation should go: another page (and optional
 * heading), an external URL, or nowhere (a repository file not in the app).
 */
export function resolveDocLink(
  href: string,
  anchors: Record<string, string>,
):
  | { kind: "page"; page: string; section?: string }
  | { kind: "external"; url: string }
  | { kind: "none" } {
  if (/^(https?:|mailto:)/i.test(href)) {
    return { kind: "external", url: href };
  }

  const [file, hash] = href.split("#");

  if (!file && hash) {
    const page = anchors[hash];
    return page
      ? { kind: "page", page, section: hash === page ? undefined : hash }
      : { kind: "none" };
  }

  const page = FILE_PAGES[file.replace(/^(\.{1,2}\/)+/, "")];

  if (page) {
    // the README is split into one page per section
    if (page === "overview" && hash) {
      return resolveDocLink(`#${hash}`, anchors);
    }

    return { kind: "page", page, section: hash || undefined };
  }

  return { kind: "none" };
}
