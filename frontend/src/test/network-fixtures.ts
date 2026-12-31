import type {
  ImportantJunctions,
  NetworkSummary,
  Road,
  SegmentDetails,
} from "@/lib/network";
import { respond as respondToOthers } from "@/test/fixtures";

const share = (mapped_length_share: number) => ({ mapped_length_share });

export const summary: NetworkSummary = {
  city: "Thrissur",
  centre: { latitude: 10.5276, longitude: 76.2144 },
  radius_km: 8,
  source: {
    url: "https://www.openstreetmap.org/copyright",
    licence: "ODbL 1.0",
    licence_url: "https://opendatacommons.org/licenses/odbl/1-0/",
  },
  data_date: "2026-01-02T03:04:05Z",
  version: "abc-1",
  junctions: 1200,
  dead_ends: 300,
  segments: 2500,
  length_km: 200,
  oneway_length_km: 20,
  classes: [
    { road_class: "primary", road_group: "primary", length_km: 50, assumed_speed_kmh: 50 },
    { road_class: "residential", road_group: "local", length_km: 150, assumed_speed_kmh: 25 },
  ],
  sources: {
    name: share(0.5),
    oneway: share(0.4),
    lanes: share(0.3),
    speed: share(0.2),
    bridge: share(0.1),
  },
  routing: { junctions: 1100, segments: 2400, length_km: 190 },
  excluded: {
    segments: 100,
    length_km: 10,
    reasons: { not_connected: { segments: 100, length_km: 10 } },
    roads_left_out: {
      "no public access for motor vehicles": { roads: 4, length_km: 2.5 },
    },
  },
  importance_spacing_m: 500,
};

export const junctions: ImportantJunctions = {
  places: 1500,
  junctions: [
    {
      rank: 1,
      id: 11,
      name: "Test Junction",
      roads: ["High Road"],
      latitude: 10.5376,
      longitude: 76.2144,
      route_share: 0.207,
    },
    {
      rank: 2,
      id: 12,
      name: null,
      roads: ["High Road", "Palace Road"],
      latitude: 10.5276,
      longitude: 76.2344,
      route_share: 0.1,
    },
  ],
};

export const roads: Road[] = [
  {
    name: "High Road",
    refs: ["SH 1"],
    road_group: "primary",
    length_km: 3.4,
    longest_segment_id: 1000,
    middle: { latitude: 10.53, longitude: 76.21 },
    bounds: { west: 76.2, south: 10.5, east: 76.3, north: 10.6 },
  },
];

export const segment: SegmentDetails = {
  id: 1000,
  osm_url: "https://www.openstreetmap.org/way/1",
  name: "High Road",
  ref: "SH 1",
  road_class: "primary",
  oneway: { value: true, source: "mapped" },
  lanes: { value: 2, source: "assumed" },
  mapped_lanes: null,
  speed_kmh: { value: 50, source: "assumed" },
  bridge: { value: false, source: "assumed" },
  tunnel: false,
  roundabout: false,
  length_m: 1250,
  free_flow_seconds: 90,
  routable: true,
  start: { id: 11, kind: "junction", name: "Test Junction", roads: [] },
  end: { id: 13, kind: "dead_end", name: null, roads: ["High Road"] },
};

/** Answers every request of the page. */
export async function respond(url: string): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  const path = pathname.replace("/api/v1/network/", "");
  if (path === "summary") return Response.json(summary);
  if (path === "junctions") return Response.json(junctions);
  if (path === "roads") {
    const query = searchParams.get("query")?.toLowerCase() ?? "";
    const found = roads.filter(({ name }) => name.toLowerCase().includes(query));
    return Response.json({ roads: found });
  }
  if (path === "segments/2000") {
    return Response.json({
      ...segment,
      id: 2000,
      name: null,
      speed_kmh: { value: 30, source: "mapped" },
      lanes: { value: 2, source: "corrected" },
      mapped_lanes: 4,
    });
  }
  if (path.startsWith("segments/")) return Response.json(segment);
  return respondToOthers(url);
}
