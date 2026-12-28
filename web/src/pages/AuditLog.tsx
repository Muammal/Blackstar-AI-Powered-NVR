import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import useSWR from "swr";
import useSWRInfinite from "swr/infinite";
import { LuDownload, LuScrollText } from "react-icons/lu";
import { baseUrl } from "@/api/baseUrl";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { resolveCameraName } from "@/hooks/use-camera-friendly-name";
import { FrigateConfig } from "@/types/frigateConfig";
import {
  AuditEntry,
  AuditFilters,
  AuditFilterOptions,
  AuditPage,
  auditQuery,
  UNKNOWN_USER,
} from "@/components/blackstar/auditLog";

const ALL = "all";
const RESULTS = ["ok", "denied", "failed"] as const;

/** Black Star: who signed in, viewed footage or incidents, or changed things. */
export default function AuditLog() {
  const { t, i18n } = useTranslation(["common"]);
  const { data: config } = useSWR<FrigateConfig>("config", {
    revalidateOnFocus: false,
  });
  const { data: options } = useSWR<AuditFilterOptions>("audit/filters", {
    revalidateOnFocus: false,
  });
  const [filters, setFilters] = useState<AuditFilters>({});

  const { data, error, isLoading, isValidating, size, setSize } =
    useSWRInfinite<AuditPage>(
      (_index: number, previous: AuditPage | null) =>
        previous && previous.next === null
          ? null
          : `audit?${auditQuery(filters, previous?.next)}`,
      { revalidateOnFocus: false },
    );

  useEffect(() => {
    document.title = t("audit.documentTitle");
  }, [t]);

  const entries = useMemo(
    () => data?.flatMap((page) => page.entries) ?? [],
    [data],
  );
  const hasMore = !!data && data[data.length - 1]?.next !== null;

  const update = useCallback(
    (change: Partial<AuditFilters>) =>
      setFilters((current) => ({ ...current, ...change })),
    [],
  );

  const formatTime = useCallback(
    (timestamp: number) =>
      new Date(timestamp * 1000).toLocaleString(i18n.language, {
        dateStyle: "medium",
        timeStyle: "medium",
      }),
    [i18n.language],
  );

  const userName = useCallback(
    (user: string) => {
      if (user === UNKNOWN_USER) return t("audit.unknownUser");
      if (user === "anonymous") return t("audit.internal");
      return user;
    },
    [t],
  );

  const targetName = useCallback(
    (entry: AuditEntry) => {
      if (entry.action === "system.camera_set" && entry.target === "*") {
        return t("audit.wholeSystem");
      }
      return config?.cameras[entry.target]
        ? resolveCameraName(config, entry.target)
        : entry.target;
    },
    [config, t],
  );

  const detailText = useCallback(
    (entry: AuditEntry) =>
      Object.entries(entry.detail)
        .map(([key, value]) => {
          if (key === "permanent") return t("audit.detail.permanent");
          const shown =
            (key === "start" || key === "end") && typeof value === "number"
              ? formatTime(value)
              : String(value);
          return `${t(`audit.detail.${key}`)}: ${shown}`;
        })
        .join(" · "),
    [formatTime, t],
  );

  return (
    <div className="flex size-full flex-col gap-3 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <LuScrollText className="size-5 text-primary" />
            <h2 className="text-lg font-semibold text-primary">
              {t("audit.title")}
            </h2>
          </div>
          <p className="text-sm text-muted-foreground">
            <bdi>
              {t("audit.description")}{" "}
              {options &&
                (options.retain_days > 0
                  ? t("audit.retention", { days: options.retain_days })
                  : t("audit.retentionForever"))}
            </bdi>
          </p>
        </div>
        <Button asChild size="sm">
          <a
            href={`${baseUrl}api/audit/export?${auditQuery(filters)}`}
            download
          >
            <LuDownload className="mr-1.5 size-4" />
            {t("audit.export")}
          </a>
        </Button>
      </div>

      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        <FilterSelect
          id="audit-user"
          label={t("audit.column.user")}
          value={filters.user}
          options={(options?.users ?? []).map((user) => ({
            value: user,
            label: userName(user),
          }))}
          onChange={(user) => update({ user })}
        />
        <FilterSelect
          id="audit-category"
          label={t("audit.category.label")}
          value={filters.category}
          options={(options?.categories ?? []).map((category) => ({
            value: category,
            label: t(`audit.category.${category}`),
          }))}
          onChange={(category) => update({ category })}
        />
        <FilterSelect
          id="audit-result"
          label={t("audit.column.result")}
          value={filters.result}
          options={RESULTS.map((result) => ({
            value: result,
            label: t(`audit.result.${result}`),
          }))}
          onChange={(result) => update({ result })}
        />
        <div className="space-y-1">
          <Label htmlFor="audit-from">{t("audit.from")}</Label>
          <Input
            id="audit-from"
            type="date"
            className="dark:[color-scheme:dark]"
            max={filters.to}
            value={filters.from ?? ""}
            onChange={(e) => update({ from: e.target.value || undefined })}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-to">{t("audit.to")}</Label>
          <Input
            id="audit-to"
            type="date"
            className="dark:[color-scheme:dark]"
            min={filters.from}
            value={filters.to ?? ""}
            onChange={(e) => update({ to: e.target.value || undefined })}
          />
        </div>
      </div>

      <div className="scrollbar-container min-h-0 flex-1 overflow-y-auto rounded-lg border border-secondary-highlight">
        {isLoading ? (
          <ActivityIndicator className="p-8" />
        ) : error && !data ? (
          <p role="alert" className="p-6 text-sm text-danger">
            {t("audit.loadFailed")}
          </p>
        ) : entries.length === 0 ? (
          <p className="p-6 text-sm text-muted-foreground">
            {t("audit.empty")}
          </p>
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("audit.column.time")}</TableHead>
                  <TableHead>{t("audit.column.user")}</TableHead>
                  <TableHead>{t("audit.column.action")}</TableHead>
                  <TableHead>{t("audit.column.target")}</TableHead>
                  <TableHead>{t("audit.column.result")}</TableHead>
                  <TableHead>{t("audit.column.ip")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {entries.map((entry) => (
                  <TableRow key={entry.id} className="[&>td]:py-2">
                    <TableCell className="whitespace-nowrap">
                      {/* bdi: Arabic text keeps its order in this left-to-right layout */}
                      <bdi>{formatTime(entry.timestamp)}</bdi>
                    </TableCell>
                    <TableCell>
                      <div className="text-primary">{userName(entry.user)}</div>
                      <div className="text-xs text-muted-foreground">
                        {entry.role &&
                          t(`role.${entry.role}`, { defaultValue: entry.role })}
                      </div>
                    </TableCell>
                    <TableCell>
                      {t(`audit.action.${entry.action}`, {
                        defaultValue: entry.action,
                      })}
                    </TableCell>
                    <TableCell className="max-w-md break-words">
                      <div className="text-primary">{targetName(entry)}</div>
                      <div className="text-xs text-muted-foreground">
                        <bdi>{detailText(entry)}</bdi>
                      </div>
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          entry.result === "ok" ? "secondary" : "destructive"
                        }
                      >
                        {t(`audit.result.${entry.result}`)}
                      </Badge>
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.ip}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {hasMore && (
              <div className="flex justify-center p-3">
                <Button
                  size="sm"
                  disabled={isValidating}
                  onClick={() => setSize(size + 1)}
                >
                  {t("audit.loadMore")}
                </Button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

type FilterSelectProps<T extends string> = {
  id: string;
  label: string;
  value: T | undefined;
  options: { value: T; label: string }[];
  onChange: (value: T | undefined) => void;
};

function FilterSelect<T extends string>({
  id,
  label,
  value,
  options,
  onChange,
}: FilterSelectProps<T>) {
  const { t } = useTranslation(["common"]);
  // select items cannot have an empty value, and the unknown user is ""
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <Select
        value={value === undefined ? ALL : `=${value}`}
        onValueChange={(next) =>
          onChange(next === ALL ? undefined : (next.slice(1) as T))
        }
      >
        <SelectTrigger id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>{t("audit.all")}</SelectItem>
          {options.map((option) => (
            <SelectItem key={option.value} value={`=${option.value}`}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
