import type { Dataset } from "@/lib/analytics";
import { get, post } from "@/lib/api";
import type { LevelKey } from "@/lib/congestion";
import { formatClock, formatDate, formatLongDate } from "@/lib/format";

export type Source = "historical_replay" | "simulated";
export type Kind = "sudden_drop" | "unusual_congestion" | "missing_data" | "stuck_sensor";
export type Severity = "low" | "medium" | "high";
export type Status = "new" | "confirmed" | "dismissed" | "closed";

export const SOURCES: { key: Source; label: string }[] = [
  { key: "historical_replay", label: "Historical replay, 2017" },
  { key: "simulated", label: "Simulated traffic" },
];
export const KINDS: Record<Kind, string> = {
  sudden_drop: "Sudden speed drop",
  unusual_congestion: "Congestion at an unusual time",
  missing_data: "Missing sensor data",
  stuck_sensor: "Stuck sensor",
};
export const SEVERITIES: Record<Severity, string> = {
  high: "High",
  medium: "Medium",
  low: "Low",
};
export const STATUSES: Record<Status, string> = {
  new: "New",
  confirmed: "Confirmed",
  dismissed: "Dismissed",
  closed: "Closed",
};

export interface SourceInfo {
  source: Source;
  version: string;
  total: number;
  counts: {
    kind: Record<Kind, number>;
    severity: Record<Severity, number>;
    status: Record<Status, number>;
  };
  first_date: string | null;
  last_date: string | null;
  simulated_days: number[] | null;
  /** For the attribution of the readings. */
  data: Pick<Dataset, "name" | "licence" | "licence_url" | "source_url"> | null;
  /** Results with artificial events. */
  historical: {
    artificial_events: number;
    share_found: number;
    median_delay_minutes: number;
    alerts_per_sensor_day: number;
    by_size: Record<"small" | "medium" | "large", number>;
  } | null;
  /** Results with incidents of the simulation. */
  simulated: {
    incidents: number;
    found: number;
    missed: number;
    false_alerts: number;
    normal_days: number;
  } | null;
}

export interface AlertPoint {
  id: string;
  kind: Kind;
  severity: Severity;
  status: Status;
  place: string;
  latitude: number;
  longitude: number;
}

/** Alerts of the replay have dates, those of simulated days only a day number and times. */
export interface Alert extends AlertPoint {
  source: Source;
  level: LevelKey | null;
  started_at: string | null;
  detected_at: string | null;
  ended_at: string | null;
  simulated_day: number | null;
  start_time: string | null;
  detected_time: string | null;
  end_time: string | null;
  detection_minutes: number;
  reason: string;
  figures: {
    places: number;
    duration_minutes: number;
    free_flow_kmh: number | null;
    lowest_speed_kmh: number | null;
    normal_speed_kmh: number | null;
  };
  /** No longer found by the detection, and kept because of its history. */
  outdated: boolean;
}

export interface AlertSite {
  id: string;
  name: string;
  started_at: string | null;
  ended_at: string | null;
  start_time: string | null;
  end_time: string | null;
  latitude: number | null;
  longitude: number | null;
  geometry: { type: "LineString"; coordinates: [number, number][] } | null;
}

export interface SpeedPoint {
  at: string | null;
  time: string | null;
  actual_kmh: number | null;
  normal_kmh: number | null;
  normal_low_kmh: number | null;
}

export interface AlertDetails extends Alert {
  time_zone: string | null;
  interval_minutes: number;
  sites: AlertSite[];
  series: SpeedPoint[];
  history: {
    from_status: Status;
    to_status: Status;
    note: string | null;
    changed_at: string;
  }[];
}

export interface AlertList {
  time_zone: string | null;
  total: number;
  offset: number;
  alerts: Alert[];
}

export interface AlertFilters {
  kind: Kind | "";
  severity: Severity | "";
  status: Status | "";
  /** Local ISO dates of the replay. */
  startDate: string;
  endDate: string;
  simulatedDay: string;
  sort: "time" | "severity";
}

export const NO_FILTERS: AlertFilters = {
  kind: "",
  severity: "",
  status: "",
  startDate: "",
  endDate: "",
  simulatedDay: "",
  sort: "time",
};
export const PAGE_SIZE = 10;

const BASE = "/api/v1/alerts";

/** Leaves out empty filters and those that do not belong to the source. */
export function toAlertQuery(source: Source, filters: AlertFilters): string {
  const parameters = new URLSearchParams({ source });
  const add = (name: string, value: string) => value && parameters.set(name, value);
  add("kind", filters.kind);
  add("severity", filters.severity);
  add("status", filters.status);
  if (source === "simulated") {
    add("simulated_day", filters.simulatedDay);
  } else {
    add("start_date", filters.startDate);
    add("end_date", filters.endDate);
  }
  return parameters.toString();
}

export const getAlertsInfo = () => get<{ sources: SourceInfo[] }>(`${BASE}/info`, "sources");
export const getAlerts = (query: string) => get<AlertList>(`${BASE}?${query}`, "alerts");
export const getAlertPoints = (query: string) =>
  get<{ points: AlertPoint[] }>(`${BASE}/points?${query}`, "points");
export const getAlert = (id: string) => get<AlertDetails>(`${BASE}/${id}`, "history");
/** Refused if the alert no longer has the status on which the decision was based. */
export const changeStatus = (id: string, from: Status, to: Status, note: string) =>
  post<AlertDetails>(`${BASE}/${id}/status`, "history", {
    status: to,
    expected_status: from,
    ...(note.trim() && { note: note.trim() }),
  });

/** For example "Thursday 1 June 2017" or "Simulated day 201". */
export const formatAlertDay = (
  alert: Pick<Alert, "started_at" | "simulated_day">,
  timeZone: string | null,
) =>
  alert.started_at
    ? formatLongDate(alert.started_at, timeZone ?? undefined)
    : `Simulated day ${alert.simulated_day}`;

/** For example "08:20 to 09:05". An end on another day is written in full. */
export function formatAlertTimes(
  { started_at, ended_at, start_time, end_time }: Pick<
    Alert,
    "started_at" | "ended_at" | "start_time" | "end_time"
  >,
  timeZone: string | null,
): string {
  if (!started_at || !ended_at) return `${start_time} to ${end_time}`;
  const zone = timeZone ?? undefined;
  const sameDay = formatLongDate(started_at, zone) === formatLongDate(ended_at, zone);
  const end = `${sameDay ? "" : `${formatDate(ended_at, zone)}, `}${formatClock(ended_at, zone)}`;
  return `${formatClock(started_at, zone)} to ${end}`;
}

/** For example "25 minutes" or "3 hours 20 minutes". */
export function formatDuration(minutes: number): string {
  const name = (count: number, unit: string) =>
    count ? [`${count} ${unit}${count === 1 ? "" : "s"}`] : [];
  const parts = [...name(Math.floor(minutes / 60), "hour"), ...name(minutes % 60, "minute")];
  return parts.join(" ") || "0 minutes";
}
