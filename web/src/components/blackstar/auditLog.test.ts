import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { auditQuery, UNKNOWN_USER } from "./auditLog";

describe("auditQuery", () => {
  it("covers the whole last day", () => {
    const params = new URLSearchParams(
      auditQuery({ from: "2026-12-31", to: "2026-12-31" }),
    );
    expect(Number(params.get("after"))).toBe(
      new Date(2026, 11, 31).getTime() / 1000,
    );
    expect(Number(params.get("before"))).toBe(
      new Date(2027, 0, 1).getTime() / 1000,
    );
  });

  it("can filter by the unknown user, and leaves unset filters out", () => {
    expect(auditQuery({ user: UNKNOWN_USER })).toBe("user=");
    expect(auditQuery({})).toBe("");
    expect(auditQuery({ category: "face" }, 7)).toBe(
      "category=face&before_id=7",
    );
  });
});

describe("audit log translations", () => {
  const load = (language: string) =>
    JSON.parse(
      readFileSync(
        resolve(__dirname, `../../../public/locales/${language}/common.json`),
        "utf-8",
      ),
    ).audit;

  const keys = (value: unknown, path = ""): string[] =>
    typeof value === "object" && value !== null
      ? Object.entries(value).flatMap(([k, v]) => keys(v, `${path}.${k}`))
      : [path];

  it("has the same texts in English and Arabic", () => {
    expect(keys(load("ar")).sort()).toEqual(keys(load("en")).sort());
  });
});
