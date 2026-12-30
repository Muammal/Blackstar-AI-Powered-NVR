export type IncidentStatus = "new" | "in_progress" | "handled";

/** confirmed: really unauthorized; authorized: allowed to be there;
 * mistake: the system was wrong. */
export const INCIDENT_OUTCOMES = [
  "confirmed",
  "authorized",
  "mistake",
] as const;
export type IncidentOutcome = (typeof INCIDENT_OUTCOMES)[number];

export type IncidentLogEntry = {
  time: number;
  user: string;
} & (
  | {
      action: "status";
      status: IncidentStatus;
      outcome?: IncidentOutcome;
      text?: string;
    }
  | { action: "note"; text: string }
  | { action: "keep"; keep: boolean }
);

export type IncidentHandling = {
  status: IncidentStatus;
  outcome: IncidentOutcome | null;
  user: string | null;
  updated: number | null;
  keep: boolean;
  log: IncidentLogEntry[];
  /** the person was seen again well after the incident was closed */
  seen_again: boolean;
};

export type IncidentSighting = {
  timestamp: number;
  camera: string;
  event_id: string;
  image: string;
};

/** Black Star: one unauthorized person, seen on one or more cameras. */
export type Incident = {
  id: string;
  reason: "unknown" | "expired" | "not_yet_valid" | "spoof";
  name: string | null;
  first_seen: number;
  last_seen: number;
  face: string | null;
  cameras: string[];
  events: string[];
  sightings: IncidentSighting[];
  handling: IncidentHandling;
};
