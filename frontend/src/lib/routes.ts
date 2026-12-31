import { get } from "@/lib/api";
import type { Bounds } from "@/lib/network";

export interface Position {
  latitude: number;
  longitude: number;
}

/** A place that was chosen as start or destination. */
export interface Place extends Position {
  label: string;
}

export type Objective = "fastest" | "shortest" | "lowest_emissions";

export interface RouteStep {
  kind:
    | "depart"
    | "continue"
    | "left"
    | "right"
    | "u_turn"
    | "roundabout"
    | "exit"
    | "arrive";
  instruction: string;
  road: string | null;
  distance_m: number;
  duration_s: number;
  position: Position;
  /** Longest segment of the step. */
  segment_id: number | null;
}

export interface Route {
  distance_m: number;
  duration_s: number;
  junction_delay_s: number;
  co2_g: number;
  assumed_speed_share: number;
  overlap: number;
  road_names: string[];
  unclear_gates: Position[];
  segment_ids: number[];
  steps: RouteStep[];
  geometry: { type: "LineString"; coordinates: [number, number][] };
}

export interface RoutePoint extends Position {
  road_latitude: number;
  road_longitude: number;
  distance_m: number;
  segment_id: number;
  road: string | null;
}

export interface RoutePlan {
  objective: Objective;
  start: RoutePoint;
  destination: RoutePoint;
  closed_segments: number[];
  routes: Route[];
  /** The best route without the closures, or null if nothing is closed. */
  original: Route | null;
}

export interface RoutingInfo {
  city: string;
  centre: Position;
  radius_km: number;
  data_date: string;
  version: string;
  vehicle: { name: string; source: string; source_url: string; source_licence: string };
}

export interface ClosedRoad {
  id: number;
  name: string;
}

/** The API accepts no more closures in one request. */
export const MOST_CLOSURES = 20;

export const OBJECTIVES: { key: Objective; label: string }[] = [
  { key: "fastest", label: "Fastest" },
  { key: "shortest", label: "Shortest" },
  { key: "lowest_emissions", label: "Lowest CO₂" },
];

/** Every route has its own colour and pattern. Dashes are in multiples of the width. */
export const ROUTE_STYLES = [
  { color: "var(--color-route-1)", dash: null },
  { color: "var(--color-route-2)", dash: [2.5, 1] },
  { color: "var(--color-route-3)", dash: [1, 0.8] },
] as const;

const BASE = "/api/v1/routes";

export const getRoutingInfo = () => get<RoutingInfo>(`${BASE}/info`, "vehicle");
export const getPlan = (query: string) => get<RoutePlan>(`${BASE}?${query}`, "routes");

/** The query of a plan, or null while a place is missing. */
export function createQuery(
  start: Place | null,
  destination: Place | null,
  objective: Objective,
  closed: ClosedRoad[],
): string | null {
  if (!start || !destination) return null;
  const query = new URLSearchParams({
    start_latitude: start.latitude.toFixed(6),
    start_longitude: start.longitude.toFixed(6),
    destination_latitude: destination.latitude.toFixed(6),
    destination_longitude: destination.longitude.toFixed(6),
    objective,
  });
  for (const { id } of closed) query.append("closed", String(id));
  return query.toString();
}

export function getLineBounds(lines: [number, number][][]): Bounds {
  const points = lines.flat();
  const longitudes = points.map(([longitude]) => longitude);
  const latitudes = points.map(([, latitude]) => latitude);
  return {
    west: Math.min(...longitudes),
    south: Math.min(...latitudes),
    east: Math.max(...longitudes),
    north: Math.max(...latitudes),
  };
}

export function formatDistance(metres: number): string {
  if (metres < 1000) return `${Math.round(metres / 10) * 10} m`;
  return `${(metres / 1000).toFixed(1)} km`;
}

/** Whole minutes, as estimates are not more exact than that. */
export function formatDuration(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "< 1 min";
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export const formatEmissions = (grams: number) =>
  grams < 1000 ? `${Math.round(grams / 10) * 10} g` : `${(grams / 1000).toFixed(2)} kg`;

/** A difference with its sign, such as "+1.2 km", or "No change". */
export function formatChange(
  value: number,
  original: number,
  unit: "km" | "min" | "g",
): string {
  const scale = { km: 1000, min: 60, g: 1 }[unit];
  const difference = Math.abs(value - original) / scale;
  // Emissions are rounded to 10 g, as in the comparison.
  const size =
    unit === "g" ? String(Math.round(difference / 10) * 10) : difference.toFixed(1);
  if (Number(size) === 0) return "No change";
  return `${value > original ? "+" : "−"}${size} ${unit}`;
}
