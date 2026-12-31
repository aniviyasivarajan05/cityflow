import type { ScaleStep } from "@/lib/analytics";
import { get } from "@/lib/api";
import { formatDecimal } from "@/lib/format";

/** Average over the repetitions and the standard deviation between them. */
export interface Spread {
  mean: number | null;
  sd: number | null;
}

export interface Assumption {
  key: string;
  label: string;
  value: unknown;
  basis: "sourced" | "assumed";
  reason: string;
  source: string | null;
  source_title: string | null;
}

export interface SeedRun {
  seed: number;
  inserted: number;
  never_entered: number;
  unfinished: number;
  teleported: number;
  collisions: number;
  gridlock_minutes: number;
}

export interface NetworkInterval {
  time: string;
  speed_kmh: Spread;
  vehicles: Spread;
  queue_vehicles: Spread;
  congested_share: Spread;
}

export interface SimulationInfo {
  program: string;
  /** Identifies the roads, the assumptions and the program behind the results. */
  version: string;
  network_data_date: string;
  interval_minutes: number;
  few_vehicles: number;
  congestion_ratio: number;
  trips_per_seed: number;
  area: {
    latitude: number;
    longitude: number;
    radius_m: number;
    segments: number;
    length_km: number;
    matched_length_share: number;
    segments_without_traffic: number;
  };
  seeds: SeedRun[];
  intervals: NetworkInterval[];
  assumptions: Assumption[];
}

export interface SimulatedRoad {
  id: number;
  name: string | null;
  road_class: string;
  length_m: number;
  /** Why the road has no results. */
  problem: string | null;
  geometry: { type: "LineString"; coordinates: [number, number][] };
}

export interface SegmentState {
  id: number;
  status: "speed" | "few_vehicles";
  vehicles: number;
  /** Null with too few vehicles. */
  speed_kmh: number | null;
  speed_ratio: number | null;
  queue_vehicles: number;
}

export interface SlowRoad extends SegmentState {
  name: string | null;
  road_class: string;
  length_m: number;
}

export interface NetworkState {
  version: string;
  time: string;
  until: string;
  summary: NetworkInterval;
  judged_segments: number;
  segments: SegmentState[];
  slowest: SlowRoad[];
}

export interface SegmentInterval {
  time: string;
  status: SegmentState["status"];
  vehicles: Spread;
  speed_kmh: Spread;
  speed_ratio: number | null;
  queue_vehicles: Spread;
  waiting_seconds: number | null;
}

export interface SegmentDay {
  version: string;
  id: number;
  name: string | null;
  road_class: string;
  oneway: boolean;
  length_m: number;
  free_flow_kmh: number | null;
  problem: string | null;
  intervals: SegmentInterval[];
}

const BASE = "/api/v1/simulation";

export const getInfo = () => get<SimulationInfo>(`${BASE}/info`, "intervals");
export const getRoads = () =>
  get<{ version: string; roads: SimulatedRoad[] }>(`${BASE}/roads`, "roads");
export const getState = (time: string) =>
  get<NetworkState>(`${BASE}/network?${new URLSearchParams({ time })}`, "segments");
export const getDay = (id: string) =>
  get<SegmentDay>(`${BASE}/segments/${id}`, "intervals");

/** Slowest first. Slower roads are also drawn wider, so colour is not the only sign. */
export const RATIO_STEPS: (ScaleStep & { width: number })[] = [
  { from: 0, label: "Below 50%", color: "var(--color-scale-5)", width: 7 },
  { from: 0.5, label: "50 to 70%", color: "var(--color-scale-4)", width: 5.5 },
  { from: 0.7, label: "70 to 85%", color: "var(--color-scale-3)", width: 4 },
  { from: 0.85, label: "85 to 95%", color: "var(--color-scale-2)", width: 3 },
  { from: 0.95, label: "95% or more", color: "var(--color-scale-1)", width: 2.5 },
];

export const getRoadLabel = ({ name }: { name: string | null }) => name ?? "Unnamed road";

/** For example "18.2 ± 0.9". */
export function formatSpread(
  { mean, sd }: Spread,
  format: (value: number) => string = formatDecimal,
): string {
  if (mean === null) return "Not available";
  return sd === null ? format(mean) : `${format(mean)} ± ${format(sd)}`;
}

/** The time at which the whole area is slowest. */
export function findSlowestTime(intervals: NetworkInterval[]): number {
  const speeds = intervals.map(({ speed_kmh }) => speed_kmh.mean ?? Infinity);
  return Math.max(speeds.indexOf(Math.min(...speeds)), 0);
}

/** "09:15" becomes 555. */
export function toMinutes(time: string): number {
  const [hours, minutes] = time.split(":").map(Number);
  return hours * 60 + minutes;
}

export function formatMinutes(minutes: number): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
}

/** The longest road segment with results for every name, in alphabetical order. */
export function listNamedRoads(roads: SimulatedRoad[]): SimulatedRoad[] {
  const longest = new Map<string, SimulatedRoad>();
  for (const road of roads) {
    if (!road.name || road.problem) continue;
    const known = longest.get(road.name);
    if (!known || road.length_m > known.length_m) longest.set(road.name, road);
  }
  return [...longest.values()].toSorted((a, b) => a.name!.localeCompare(b.name!));
}

/** Shows a value of the configuration, which can be a list or a table. */
export function formatValue(value: unknown): string {
  // Shares such as 0.028 would lose their meaning with the usual single decimal.
  if (typeof value === "number") {
    return value.toLocaleString("en", { maximumFractionDigits: 5 });
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) return value.map(formatValue).join(", ");
  if (value && typeof value === "object") {
    return Object.entries(value)
      .map(([name, part]) => `${name.replaceAll("_", " ")}: ${formatValue(part)}`)
      .join("; ");
  }
  return String(value).replaceAll("_", " ");
}
