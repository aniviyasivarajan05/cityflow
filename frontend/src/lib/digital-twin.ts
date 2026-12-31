import { get, post } from "@/lib/api";
import { formatDecimal, formatNumber } from "@/lib/format";
import { formatMinutes, toMinutes, type Spread } from "@/lib/simulation";

export type Direction = "both" | "forward" | "backward";
export type ScenarioState = "queued" | "running" | "finished" | "failed" | "cancelled";
export type WorkerState = "running" | "stopped" | "unknown";

export interface Closure {
  segment_id: number;
  direction: Direction;
}

export interface DemandLevel {
  key: string;
  label: string;
  description: string;
  centre_trips: number;
  /** Computing time per simulated minute, or null before the first scenario. */
  seconds_per_minute: number | null;
}

export interface TwinInfo {
  /** Name and release of the simulation program. Null until the settings are stored again. */
  program: string | null;
  /** Identifies the roads, the settings and the program behind the results. */
  version: string;
  network_data_date: string;
  limits: {
    most_closed_roads: number;
    shortest_closure_minutes: number;
    longest_closure_minutes: number;
    shortest_window_minutes: number;
    longest_window_minutes: number;
    earliest_time: string;
    latest_time: string;
    most_waiting: number;
    time_limit_minutes: number;
  };
  levels: DemandLevel[];
  seeds: number;
  warm_up_minutes: number;
  clearing_minutes: number;
  informed_share: number;
}

export interface TwinRoad {
  id: number;
  name: string | null;
  road_class: string;
  length_m: number;
  directions: ("forward" | "backward")[];
  geometry: { type: "LineString"; coordinates: [number, number][] };
}

export interface ScenarioRequest {
  name: string;
  closures: Closure[];
  closure_start: string;
  closure_end: string;
  window_start: string;
  window_end: string;
  level: string;
}

export interface Scenario extends ScenarioRequest {
  id: string;
  example: boolean;
  state: ScenarioState;
  cancel_requested: boolean;
  progress: number;
  step: string | null;
  error: string | null;
  /** The roads or the assumptions have changed since. */
  outdated: boolean;
  created_at: string;
  finished_at: string | null;
  seconds: number | null;
  baseline_reused: boolean | null;
}

export interface ScenarioList {
  /** Changes with the roads and the settings. */
  version: string;
  worker: { state: WorkerState };
  scenarios: Scenario[];
}

export interface Difference {
  before: Spread;
  after: Spread;
  change: Spread;
  /** Larger than expected from random variation between the repetitions. */
  clear: boolean;
  seeds: number;
}

export type Outcome =
  | "finished"
  | "unfinished"
  | "never_entered"
  | "cannot_start"
  | "cannot_reach";

export type FigureName =
  | "travel_s"
  | "delay_s"
  | "distance_m"
  | "travel_with_unfinished_s"
  | "queue_m"
  | "standing"
  | "not_completed"
  | "trips"
  | "compared_trips";

export interface JunctionQueue extends Difference {
  junction_id: number;
  roads: string[];
  longitude: number;
  latitude: number;
}

export interface SegmentChange {
  id: number;
  vehicles_before: number;
  vehicles_after: number;
  vehicles_change_sd: number | null;
  vehicles_clear: boolean;
  speed_kmh_before: number | null;
  speed_kmh_after: number | null;
  standing_before: number;
  standing_after: number;
}

export interface ScenarioResults {
  figures: Record<FigureName, Difference> & {
    outcomes: Record<Outcome, Difference>;
    problems: Record<"teleported" | "overlaps" | "gridlock_minutes", Difference>;
  };
  gained: number[];
  lost: number[];
  junctions: JunctionQueue[];
  seeds: {
    seed: number;
    trips: number;
    not_completed_before: number;
    not_completed_after: number;
  }[];
  isolated: { segments: number[]; length_m: number; share: number };
  ring_vehicles_per_hour: number | null;
  segments: SegmentChange[];
}

export interface ScenarioDetails {
  scenario: Scenario;
  results: ScenarioResults | null;
}

const BASE = "/api/v1/digital-twin";
/** Starts the worker from the project root. */
export const WORKER_COMMAND =
  ".\\.venv-simulation\\Scripts\\python.exe -m simulation worker";

export const getTwinInfo = () => get<TwinInfo>(`${BASE}/info`, "levels");
export const getTwinRoads = () =>
  get<{ version: string; roads: TwinRoad[] }>(`${BASE}/roads`, "roads");
export const getScenarios = () => get<ScenarioList>(`${BASE}/scenarios`, "scenarios");
/** The query is the id and the state, so that a finished scenario is loaded again. */
export const getScenario = (query: string) =>
  get<ScenarioDetails>(`${BASE}/scenarios/${query.split(":")[0]}`, "scenario");
export const createScenario = (request: ScenarioRequest) =>
  post<{ scenario: Scenario; reused: boolean; warning: string | null }>(
    `${BASE}/scenarios`,
    "scenario",
    request,
  );
export const cancelScenario = (id: string) =>
  post<Scenario>(`${BASE}/scenarios/${id}/cancel`, "state");

export const STATE_LABELS: Record<ScenarioState, string> = {
  queued: "Waiting",
  running: "Running",
  finished: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const isActive = ({ state }: Scenario) => state === "queued" || state === "running";

const COMPASS = [
  "north",
  "north-east",
  "east",
  "south-east",
  "south",
  "south-west",
  "west",
  "north-west",
];

/** Names a direction by the compass, from one end of the road to the other. */
export function describeDirection(road: TwinRoad, direction: Direction): string {
  if (direction === "both") return road.directions.length > 1 ? "Both directions" : "One-way road";
  const points = road.geometry.coordinates;
  const [first, last] = [points[0], points[points.length - 1]];
  const sign = direction === "forward" ? 1 : -1;
  const shrink = Math.cos((first[1] * Math.PI) / 180);
  const turn =
    Math.atan2(sign * (last[0] - first[0]) * shrink, sign * (last[1] - first[1])) /
    (2 * Math.PI);
  return `Only towards the ${COMPASS[(Math.round(turn * 8) + 8) % 8]}`;
}

/** The segments of every street, in alphabetical order. */
export function groupStreets(roads: TwinRoad[]): Map<string, TwinRoad[]> {
  const streets = new Map<string, TwinRoad[]>();
  for (const road of roads) {
    if (road.name) streets.set(road.name, [...(streets.get(road.name) ?? []), road]);
  }
  return new Map([...streets].toSorted(([a], [b]) => a.localeCompare(b)));
}

/** Every quarter of an hour from `from` to `to`, both included. */
export function listTimes(from: string, to: string): string[] {
  const times = [];
  for (let minute = toMinutes(from); minute <= toMinutes(to); minute += 15) {
    times.push(formatMinutes(minute));
  }
  return times;
}

/** Null before the first scenario of this level has finished. */
export function estimateMinutes(
  info: TwinInfo,
  { level, window_start, window_end }: Omit<ScenarioRequest, "name" | "closures">,
): number | null {
  const rate = info.levels.find(({ key }) => key === level)?.seconds_per_minute;
  if (!rate) return null;
  const simulated =
    toMinutes(window_end) - toMinutes(window_start) + info.warm_up_minutes + info.clearing_minutes;
  return Math.max(1, Math.round((rate * simulated) / 60));
}

/** For example "+12.3" or "−4.0". */
export function formatChange(
  value: number,
  format: (value: number) => string = formatDecimal,
): string {
  const text = format(Math.abs(value));
  if (Number(text.replaceAll(",", "")) === 0) return text;
  return `${value > 0 ? "+" : "−"}${text}`;
}

export const formatWhole = (value: number) => formatNumber(Math.round(value));

export type TrafficView = "before" | "after" | "difference";

/** Vehicles per hour, few first. Busier roads are also drawn wider. */
export const VOLUME_STEPS = [
  { from: 0, label: "Under 100", color: "var(--color-scale-1)", width: 1.5 },
  { from: 100, label: "100 to 300", color: "var(--color-scale-2)", width: 2.5 },
  { from: 300, label: "300 to 600", color: "var(--color-scale-3)", width: 4 },
  { from: 600, label: "600 to 1,200", color: "var(--color-scale-4)", width: 5.5 },
  { from: 1200, label: "1,200 or more", color: "var(--color-scale-5)", width: 7 },
];

/** Vehicles per hour more or fewer. Smaller clear differences are not highlighted. */
export const SMALLEST_CHANGE = 10;
export const CHANGE_STEPS = [
  { from: SMALLEST_CHANGE, width: 2.5 },
  { from: 100, width: 4.5 },
  { from: 300, width: 7 },
];

const findStep = <T extends { from: number }>(steps: T[], value: number): T =>
  steps.findLast(({ from }) => value >= from) ?? steps[0];

export interface RoadStyle {
  kind: "volume" | "more" | "fewer" | "unclear" | "none";
  width: number;
  color: string;
}

export const CHANGE_COLORS = {
  more: "var(--color-brand)",
  fewer: "var(--color-road-primary)",
  unclear: "var(--color-road-service)",
};

/** How a road is drawn. `hours` is the length of the time window. */
export function getRoadStyle(
  change: SegmentChange | undefined,
  view: TrafficView,
  hours: number,
): RoadStyle {
  const unclear: RoadStyle = { kind: "unclear", width: 1.2, color: CHANGE_COLORS.unclear };
  if (!change) return { ...unclear, kind: "none" };
  if (view !== "difference") {
    const vehicles = view === "before" ? change.vehicles_before : change.vehicles_after;
    if (vehicles === 0) return { ...unclear, kind: "none" };
    const { width, color } = findStep(VOLUME_STEPS, vehicles / hours);
    return { kind: "volume", width, color };
  }
  const difference = (change.vehicles_after - change.vehicles_before) / hours;
  if (!change.vehicles_clear || Math.abs(difference) < SMALLEST_CHANGE) return unclear;
  const kind = difference > 0 ? "more" : "fewer";
  return {
    kind,
    width: findStep(CHANGE_STEPS, Math.abs(difference)).width,
    color: CHANGE_COLORS[kind],
  };
}
