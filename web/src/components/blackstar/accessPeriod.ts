// Black Star: access period helpers shared by the Face Library screens.

/** Server shape: Unix seconds, null = open-ended. Both null = permanent. */
export type AccessWindow = {
  valid_from: number | null;
  valid_until: number | null;
};

/** Form shape: datetime-local strings in the browser's time zone. */
export type AccessPeriod = {
  temporary: boolean;
  from: string;
  until: string;
};

export const HOUR = 3600 * 1000;

export function toLocalInput(ms: number): string {
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function defaultAccessPeriod(): AccessPeriod {
  const now = Date.now();
  return {
    temporary: false,
    from: toLocalInput(now),
    until: toLocalInput(now + 8 * HOUR),
  };
}

export function accessPeriodFromWindow(window?: AccessWindow): AccessPeriod {
  if (!window || (window.valid_from == null && window.valid_until == null)) {
    return defaultAccessPeriod();
  }
  const now = Date.now();
  return {
    temporary: true,
    from: toLocalInput(window.valid_from ? window.valid_from * 1000 : now),
    until: toLocalInput(
      window.valid_until ? window.valid_until * 1000 : now + 8 * HOUR,
    ),
  };
}

export function accessWindowFromPeriod(period: AccessPeriod): AccessWindow {
  if (!period.temporary) {
    return { valid_from: null, valid_until: null };
  }
  return {
    valid_from: period.from ? new Date(period.from).getTime() / 1000 : null,
    valid_until: period.until ? new Date(period.until).getTime() / 1000 : null,
  };
}

export function isAccessPeriodValid(period: AccessPeriod): boolean {
  if (!period.temporary) {
    return true;
  }
  if (!period.until) {
    return false;
  }
  return !period.from || new Date(period.until) > new Date(period.from);
}
