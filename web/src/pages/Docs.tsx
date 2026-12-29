import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import ReactMarkdown, { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { LuBookOpen, LuExternalLink, LuSearch } from "react-icons/lu";
import { Input } from "@/components/ui/input";
import { useDocDomain } from "@/hooks/use-doc-domain";
import { cn } from "@/lib/utils";
import {
  DocPage,
  buildDocs,
  resolveDocLink,
  searchDocs,
  slugify,
} from "@/utils/docs";

// Bundled at build time, so the documentation works on offline servers.
import readme from "../../../README.md?raw";
import technical from "../../../docs/TECHNICAL.md?raw";
import notices from "../../../THIRD_PARTY_NOTICES.md?raw";
import licence from "../../../LICENSE?raw";

const DOCS = buildDocs(readme, technical, notices, licence);

// README screenshots, bundled too; looked up by file name.
const SCREENSHOTS: Record<string, string> = Object.fromEntries(
  Object.entries(
    import.meta.glob<string>("../../../docs/screenshots/*.{jpg,png,webp}", {
      eager: true,
      query: "?url",
      import: "default",
    }),
  ).map(([path, url]) => [path.split("/").pop() ?? path, url]),
);

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") {
    return String(node);
  }

  if (Array.isArray(node)) {
    return node.map(textOf).join("");
  }

  if (node && typeof node === "object" && "props" in node) {
    return textOf((node.props as { children?: ReactNode }).children);
  }

  return "";
}

export default function Docs() {
  const { t } = useTranslation(["views/docs"]);
  const { getLocaleDocUrl } = useDocDomain();
  const [searchParams, setSearchParams] = useSearchParams();
  const [query, setQuery] = useState("");
  const contentRef = useRef<HTMLDivElement>(null);

  const pageSlug = searchParams.get("page") ?? "overview";
  const section = searchParams.get("section");
  const page: DocPage =
    DOCS.pages.find((p) => p.slug === pageSlug) ?? DOCS.pages[0];

  const hits = useMemo(() => searchDocs(DOCS.pages, query), [query]);
  const visible = query.trim()
    ? DOCS.pages.filter((p) => hits.has(p.slug))
    : DOCS.pages;

  useEffect(() => {
    document.title = `${page.title} - ${t("documentTitle")}`;
  }, [page.title, t]);

  // Scroll to the requested heading, or to the top of a newly opened page.
  useEffect(() => {
    const target = section ? document.getElementById(section) : null;

    if (target) {
      target.scrollIntoView({ block: "start" });
    } else {
      contentRef.current?.scrollTo({ top: 0 });
    }
  }, [page.slug, section]);

  const open = (slug: string, heading?: string) =>
    setSearchParams(
      heading ? { page: slug, section: heading } : { page: slug },
    );

  const heading =
    (Tag: "h2" | "h3" | "h4" | "h5", className: string) =>
    ({ children }: { children?: ReactNode }) => (
      <Tag
        id={slugify(textOf(children))}
        className={cn("scroll-mt-4", className)}
      >
        {children}
      </Tag>
    );

  const components: Components = {
    h1: heading("h2", "mb-3 mt-8 text-2xl font-semibold text-primary"),
    h2: heading("h2", "mb-3 mt-8 text-xl font-semibold text-primary"),
    h3: heading("h3", "mb-2 mt-6 text-lg font-semibold text-primary"),
    h4: heading("h4", "mb-2 mt-4 font-semibold text-primary"),
    h5: heading("h5", "mb-1 mt-3 font-semibold text-primary"),
    p: ({ node: _n, ...props }) => (
      <p className="my-3 leading-relaxed" {...props} />
    ),
    ul: ({ node: _n, ...props }) => (
      <ul className="my-3 list-disc space-y-1 pl-6" {...props} />
    ),
    ol: ({ node: _n, ...props }) => (
      <ol className="my-3 list-decimal space-y-1 pl-6" {...props} />
    ),
    li: ({ node: _n, ...props }) => <li className="pl-1" {...props} />,
    blockquote: ({ node: _n, ...props }) => (
      <blockquote
        className="my-3 border-l-2 border-secondary-highlight pl-4 text-muted-foreground"
        {...props}
      />
    ),
    hr: () => <hr className="my-6 border-secondary-highlight" />,
    table: ({ node: _n, ...props }) => (
      <div className="my-4 overflow-x-auto">
        <table className="w-full border-collapse text-sm" {...props} />
      </div>
    ),
    th: ({ node: _n, ...props }) => (
      <th
        className="border border-secondary-highlight bg-secondary px-3 py-2 text-left font-semibold"
        {...props}
      />
    ),
    td: ({ node: _n, ...props }) => (
      <td
        className="border border-secondary-highlight px-3 py-2 align-top"
        {...props}
      />
    ),
    pre: ({ node: _n, ...props }) => (
      <pre
        className="scrollbar-container my-3 overflow-x-auto rounded-lg bg-secondary p-3 text-xs leading-relaxed [&>code]:bg-transparent [&>code]:p-0"
        {...props}
      />
    ),
    code: ({ node: _n, className, ...props }) => (
      <code
        className={cn(
          "rounded bg-secondary px-1 py-0.5 font-mono text-[0.85em]",
          className,
        )}
        {...props}
      />
    ),
    img: ({ src = "", alt }) => {
      const url = SCREENSHOTS[String(src).split("/").pop() ?? ""];

      return url ? (
        <img
          src={url}
          alt={alt ?? ""}
          loading="lazy"
          className="my-3 w-full rounded-lg border border-secondary-highlight"
        />
      ) : null;
    },
    a: ({ node: _n, href = "", children }) => {
      const link = resolveDocLink(href, DOCS.anchors);

      if (link.kind === "external") {
        return (
          <a
            href={link.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary underline decoration-muted-foreground underline-offset-2 hover:decoration-primary"
          >
            {children}
          </a>
        );
      }

      if (link.kind === "page") {
        return (
          <a
            href={`?page=${link.page}${link.section ? `&section=${link.section}` : ""}`}
            onClick={(e) => {
              e.preventDefault();
              open(link.page, link.section);
            }}
            className="text-primary underline decoration-muted-foreground underline-offset-2 hover:decoration-primary"
          >
            {children}
          </a>
        );
      }

      return <span className="font-medium">{children}</span>;
    },
  };

  const navButton = (p: DocPage) => (
    <button
      key={p.slug}
      type="button"
      onClick={() => open(p.slug)}
      className={cn(
        "flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors",
        p.slug === page.slug
          ? "bg-secondary font-medium text-primary"
          : "text-primary-variant hover:bg-secondary/60",
      )}
    >
      <span>{p.title}</span>
      {hits.has(p.slug) && (
        <span className="rounded bg-selected/20 px-1.5 text-xs text-primary">
          {hits.get(p.slug)}
        </span>
      )}
    </button>
  );

  return (
    <div className="flex size-full flex-col gap-3 p-3 md:flex-row">
      <aside className="scrollbar-container flex max-h-[40%] shrink-0 flex-col gap-2 overflow-y-auto md:max-h-full md:w-72">
        <div className="flex items-center gap-2 px-1 pb-1">
          <LuBookOpen className="size-5 text-primary" />
          <h2 className="text-lg font-semibold text-primary">{t("title")}</h2>
        </div>

        <div className="relative px-1">
          <LuSearch className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("search")}
            aria-label={t("search")}
            className="pl-8"
          />
        </div>

        {query.trim() && !visible.length && (
          <p className="px-2 text-sm text-muted-foreground">{t("noResults")}</p>
        )}

        {(["guide", "reference"] as const).map((group) => {
          const pages = visible.filter((p) => p.group === group);
          return pages.length ? (
            <nav key={group} className="flex flex-col gap-0.5">
              <div className="px-2 pt-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t(`group.${group}`)}
              </div>
              {pages.map(navButton)}
            </nav>
          ) : null;
        })}

        <div className="mt-2 flex flex-col gap-1 border-t border-secondary-highlight px-1 pt-3">
          <div className="px-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {t("group.frigate")}
          </div>
          <a
            href={getLocaleDocUrl("/")}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2 rounded-md px-1 py-1.5 text-sm text-primary-variant hover:bg-secondary/60"
          >
            <LuExternalLink className="size-4 shrink-0" />
            {t("frigateDocs")}
          </a>
          <p className="px-1 text-xs text-muted-foreground">
            {t("frigateDocsNote")}
          </p>
        </div>
      </aside>

      <main
        ref={contentRef}
        className="scrollbar-container flex-1 overflow-y-auto rounded-lg border border-secondary-highlight px-4 pb-10 md:px-8"
      >
        <article className="mx-auto max-w-4xl text-sm text-primary md:text-base">
          {page.slug === "overview" && DOCS.title && (
            <div className="mt-6 text-sm text-muted-foreground">
              {DOCS.title}
            </div>
          )}
          <h1
            id={page.slug}
            className="mb-4 mt-2 scroll-mt-4 pt-4 text-3xl font-bold text-primary"
          >
            {page.title}
          </h1>

          {page.markdown ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
              {page.body}
            </ReactMarkdown>
          ) : (
            <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-primary-variant">
              {page.body}
            </pre>
          )}
        </article>
      </main>
    </div>
  );
}
