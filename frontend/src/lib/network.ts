import { API_BASE_URL, get } from "@/lib/api";

export type RoadGroup =
  | "trunk"
  | "primary"
  | "secondary"
  | "tertiary"
  | "local"
  | "service";

interface ValueShare {
  mapped_length_share: number;
}

export type AttributeName = "name" | "oneway" | "lanes" | "speed" | "bridge";

export interface NetworkSummary {
  city: string;
  centre: { latitude: number; longitude: number };
  radius_km: number;
  source: { url: string; licence: string; licence_url: string };
  data_date: string;
  /** Changes whenever a network is loaded. */
  version: string;
  junctions: number;
  dead_ends: number;
  segments: number;
  length_km: number;
  oneway_length_km: number;
  classes: {
    road_class: string;
    road_group: RoadGroup;
    length_km: number;
    assumed_speed_kmh: number;
  }[];
  sources: Record<AttributeName, ValueShare>;
  routing: { junctions: number; segments: number; length_km: number };
  excluded: {
    segments: number;
    length_km: number;
    reasons: Partial<
      Record<
        "not_connected" | "one_direction_only",
        { segments: number; length_km: number }
      >
    >;
    roads_left_out: Record<string, { roads: number; length_km: number }>;
  };
  importance_spacing_m: number;
}

export interface Sourced<T> {
  value: T;
  /** Corrected values differ from the source on purpose. */
  source: "mapped" | "assumed" | "corrected";
}

interface Place {
  id: number;
  name: string | null;
  /** Names of the roads that meet here. */
  roads: string[];
}

export interface SegmentEnd extends Place {
  kind: "junction" | "dead_end" | "connector" | "boundary";
}

export interface SegmentDetails {
  id: number;
  osm_url: string;
  name: string | null;
  ref: string | null;
  road_class: string;
  oneway: Sourced<boolean>;
  lanes: Sourced<number>;
  /** Number in the source if it was corrected. */
  mapped_lanes: number | null;
  speed_kmh: Sourced<number>;
  bridge: Sourced<boolean>;
  tunnel: boolean;
  roundabout: boolean;
  length_m: number;
  free_flow_seconds: number;
  routable: boolean;
  start: SegmentEnd;
  end: SegmentEnd;
}

export interface Bounds {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface Road {
  name: string;
  refs: string[];
  road_group: RoadGroup;
  length_km: number;
  longest_segment_id: number;
  /** Middle of the longest segment. */
  middle: { latitude: number; longitude: number };
  bounds: Bounds;
}

export interface ImportantJunction extends Place {
  rank: number;
  latitude: number;
  longitude: number;
  route_share: number;
}

export interface ImportantJunctions {
  places: number;
  junctions: ImportantJunction[];
}

const BASE = "/api/v1/network";

export const getSummary = () => get<NetworkSummary>(`${BASE}/summary`, "classes");
export const getJunctions = () =>
  get<ImportantJunctions>(`${BASE}/junctions?limit=10`, "junctions");
export const getSegment = (id: string) =>
  get<SegmentDetails>(`${BASE}/segments/${id}`, "length_m");
/** The search returns the best matches only. */
export const MOST_ROADS = 8;
export const searchRoads = (query: string) =>
  get<{ roads: Road[] }>(
    `${BASE}/roads?${new URLSearchParams({ query, limit: String(MOST_ROADS) })}`,
    "roads",
  );
export const getTileUrl = (version: string) =>
  `${API_BASE_URL}${BASE}/tiles/{z}/{x}/{y}.mvt?v=${encodeURIComponent(version)}`;

/** Main roads first. The width is that on the map in pixels at zoom 12. */
export const ROAD_GROUPS: {
  key: RoadGroup;
  label: string;
  color: string;
  width: number;
}[] = [
  { key: "trunk", label: "Trunk", color: "var(--color-road-trunk)", width: 3 },
  { key: "primary", label: "Primary", color: "var(--color-road-primary)", width: 2.5 },
  {
    key: "secondary",
    label: "Secondary",
    color: "var(--color-road-secondary)",
    width: 2,
  },
  {
    key: "tertiary",
    label: "Tertiary",
    color: "var(--color-road-tertiary)",
    width: 1.5,
  },
  { key: "local", label: "Local", color: "var(--color-road-local)", width: 0.6 },
  { key: "service", label: "Service", color: "var(--color-road-service)", width: 0.5 },
];

const CLASS_LABELS: Record<string, string> = {
  unclassified: "Minor road",
  residential: "Residential road",
  living_street: "Living street",
  service: "Service road",
  road: "Unknown class",
};

/** Turns an OpenStreetMap value such as "trunk_link" into "Trunk link road". */
export function getClassLabel(roadClass: string): string {
  const known = CLASS_LABELS[roadClass];
  if (known) return known;
  const base = roadClass.replace(/_link$/, "");
  const label = `${base[0].toUpperCase()}${base.slice(1)}`;
  return base === roadClass ? `${label} road` : `${label} link road`;
}

export function describePlace({ name, roads }: Place): string {
  // The name of a roundabout is also the name of one of its roads.
  if (name) return name;
  return roads.length > 0 ? roads.join(", ") : "Unnamed junction";
}

export function describeEnd(end: SegmentEnd): string {
  if (end.kind === "dead_end") return "Dead end";
  if (end.kind === "boundary") return "Edge of the area";
  if (end.kind === "connector") return "Continues as the next segment";
  return describePlace(end);
}

const KM_PER_DEGREE = 111.32;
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

type Position = NetworkSummary["centre"];

/** Tells junctions of the same road apart, such as "1.2 km north of the centre". */
export function describePosition(place: Position, centre: Position): string {
  const shrink = Math.cos((centre.latitude * Math.PI) / 180);
  const north = (place.latitude - centre.latitude) * KM_PER_DEGREE;
  const east = (place.longitude - centre.longitude) * KM_PER_DEGREE * shrink;
  const turn = Math.atan2(east, north) / (2 * Math.PI);
  const direction = COMPASS[(Math.round(turn * 8) + 8) % 8];
  return `${Math.hypot(north, east).toFixed(1)} km ${direction} of the centre`;
}

/** The square around a circle. */
export function getAreaBounds({
  centre: { latitude, longitude },
  radius_km,
}: Pick<NetworkSummary, "centre" | "radius_km">): [
  [number, number],
  [number, number],
] {
  const height = radius_km / KM_PER_DEGREE;
  const width = height / Math.cos((latitude * Math.PI) / 180);
  return [
    [longitude - width, latitude - height],
    [longitude + width, latitude + height],
  ];
}
