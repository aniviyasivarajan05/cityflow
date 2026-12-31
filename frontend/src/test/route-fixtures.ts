import type { Route, RoutePlan, RoutingInfo } from "@/lib/routes";
import { respond as respondToOthers } from "@/test/network-fixtures";

export const info: RoutingInfo = {
  city: "Thrissur",
  centre: { latitude: 10.5276, longitude: 76.2144 },
  radius_km: 8,
  data_date: "2026-01-02T03:04:05Z",
  version: "abc-1",
  vehicle: {
    name: "Average petrol car",
    source: "Test Data Book",
    source_url: "https://emissions.test/",
    source_licence: "Open Test Licence",
  },
};

const route: Route = {
  distance_m: 3000,
  duration_s: 300,
  junction_delay_s: 30,
  co2_g: 480,
  assumed_speed_share: 0.41,
  overlap: 1,
  road_names: ["High Road", "Palace Road"],
  unclear_gates: [],
  segment_ids: [1000, 1001, 1002],
  steps: [
    {
      kind: "depart",
      instruction: "Head north on High Road",
      road: "High Road",
      distance_m: 1000,
      duration_s: 100,
      position: { latitude: 10.53, longitude: 76.21 },
      segment_id: 1000,
    },
    {
      kind: "left",
      instruction: "Turn left onto Palace Road",
      road: "Palace Road",
      distance_m: 2000,
      duration_s: 200,
      position: { latitude: 10.54, longitude: 76.21 },
      segment_id: 1001,
    },
    {
      kind: "arrive",
      instruction: "Arrive at the destination",
      road: "Palace Road",
      distance_m: 0,
      duration_s: 0,
      position: { latitude: 10.54, longitude: 76.2 },
      segment_id: null,
    },
  ],
  geometry: {
    type: "LineString",
    coordinates: [
      [76.21, 10.53],
      [76.21, 10.54],
      [76.2, 10.54],
    ],
  },
};

const other: Route = {
  ...route,
  distance_m: 3400,
  duration_s: 420,
  co2_g: 1234,
  overlap: 0.25,
  segment_ids: [1000, 1005],
  unclear_gates: [{ latitude: 10.535, longitude: 76.22 }],
  steps: [{ ...route.steps[0], instruction: "Head east on High Road" }, route.steps[2]],
  geometry: {
    type: "LineString",
    coordinates: [
      [76.21, 10.53],
      [76.22, 10.535],
      [76.2, 10.54],
    ],
  },
};

const point = {
  latitude: 10.53,
  longitude: 76.21,
  road_latitude: 10.53,
  road_longitude: 76.21,
  distance_m: 0,
  segment_id: 1000,
  road: "High Road",
};

export const plan: RoutePlan = {
  objective: "fastest",
  start: point,
  destination: { ...point, segment_id: 1002 },
  closed_segments: [],
  routes: [route, other],
  original: null,
};

/** Answers every request of the page. */
export async function respond(url: string): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  if (pathname === "/api/v1/routes/info") return Response.json(info);
  if (pathname !== "/api/v1/routes") return respondToOthers(url);
  const closed = searchParams.getAll("closed").map(Number);
  return Response.json(
    closed.length > 0
      ? { ...plan, closed_segments: closed, routes: [other], original: route }
      : plan,
  );
}
