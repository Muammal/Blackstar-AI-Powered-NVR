export type AuditEntry = {
  id: number;
  timestamp: number;
  user: string;
  role: string;
  ip: string;
  /** "<category>.<what>", see RULES in frigate/blackstar_audit.py */
  action: string;
  target: string;
  detail: Record<string, string | number | boolean>;
  result: "ok" | "denied" | "failed";
};

export type AuditPage = { entries: AuditEntry[]; next: number | null };

export type AuditFilterOptions = {
  users: string[];
  categories: string[];
  retain_days: number;
};

export type AuditFilters = {
  user?: string;
  category?: string;
  result?: AuditEntry["result"];
  /** first and last day, "YYYY-MM-DD" in the browser's time zone */
  from?: string;
  to?: string;
};

/** Stored for a failed login with a user name that does not exist. */
export const UNKNOWN_USER = "";

function dayStart(day: string, offset = 0): string {
  const [year, month, date] = day.split("-").map(Number);
  // the Date constructor handles month ends and daylight saving changes
  return String(new Date(year, month - 1, date + offset).getTime() / 1000);
}

/** Query string for GET /audit and /audit/export. */
export function auditQuery(
  filters: AuditFilters,
  beforeId?: number | null,
): string {
  const params = new URLSearchParams();
  if (filters.user !== undefined) params.set("user", filters.user);
  if (filters.category) params.set("category", filters.category);
  if (filters.result) params.set("result", filters.result);
  if (filters.from) params.set("after", dayStart(filters.from));
  if (filters.to) params.set("before", dayStart(filters.to, 1));
  if (beforeId) params.set("before_id", String(beforeId));
  return params.toString();
}
