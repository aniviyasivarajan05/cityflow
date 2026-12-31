import type {
  NetworkState,
  SegmentDay,
  SegmentState,
  SimulatedRoad,
  SimulationInfo,
} from "@/lib/simulation";
import { respond as respondToOthers } from "@/test/fixtures";

export const times = ["08:00", "08:15", "08:30", "08:45"];
const speeds = [30, 24, 18.2, 27];
const spread = (mean: number | null, sd: number | null = 1) => ({ mean, sd });

const intervals = times.map((time, index) => ({
  time,
  speed_kmh: spread(speeds[index], 0.9),
  vehicles: spread(812.4, 40),
  queue_vehicles: spread(95, 12),
  congested_share: spread(0.123, 0.02),
}));

const seed = { inserted: 990, collisions: 40, unfinished: 12, gridlock_minutes: 0 };

export const info: SimulationInfo = {
  program: "Eclipse SUMO 1.29.0",
  version: "abc123",
  network_data_date: "2026-01-02T03:04:05Z",
  interval_minutes: 15,
  few_vehicles: 5,
  congestion_ratio: 0.7,
  trips_per_seed: 90000,
  area: {
    latitude: 10.52488,
    longitude: 76.21457,
    radius_m: 1500,
    segments: 3,
    length_km: 1.2,
    matched_length_share: 0.99,
    segments_without_traffic: 1,
  },
  seeds: [
    { ...seed, seed: 101, never_entered: 0, teleported: 12 },
    { ...seed, seed: 102, never_entered: 3, teleported: 31 },
  ],
  intervals,
  assumptions: [
    {
      key: "demand.vehicle_mix",
      label: "Vehicle mix",
      value: { two_wheeler: 0.6, car: 0.27 },
      basis: "sourced",
      reason: "Another city",
      source: "https://source.test/mix",
      source_title: "Mix report",
    },
    {
      key: "demand.daily_trips",
      label: "Trips",
      value: 90000,
      basis: "assumed",
      reason: "Judgement",
      source: null,
      source_title: null,
    },
  ],
};

const createRoad = (
  id: number,
  name: string | null,
  length_m: number,
  problem: string | null = null,
): SimulatedRoad => ({
  id,
  name,
  road_class: "primary",
  length_m,
  problem,
  geometry: {
    type: "LineString",
    coordinates: [
      [76.21, 10.52],
      [76.212, 10.521],
      [76.214, 10.522],
    ],
  },
});

export const roads = [
  createRoad(1000, "High Road", 120),
  createRoad(1001, "High Road", 300),
  createRoad(2000, "Bishop Road", 80),
  createRoad(3000, null, 5, "inside a joined junction"),
];

const fast: SegmentState = {
  id: 1000,
  status: "speed",
  vehicles: 210,
  speed_kmh: 38,
  speed_ratio: 0.97,
  queue_vehicles: 0.1,
};
const slow: SegmentState = {
  id: 1001,
  status: "speed",
  vehicles: 180,
  speed_kmh: 12.3,
  speed_ratio: 0.31,
  queue_vehicles: 6.25,
};
const few: SegmentState = {
  id: 2000,
  status: "few_vehicles",
  vehicles: 2,
  speed_kmh: null,
  speed_ratio: null,
  queue_vehicles: 0,
};

export function createState(time: string): NetworkState {
  const index = times.indexOf(time);
  return {
    version: info.version,
    time,
    until: times[index + 1] ?? "09:00",
    summary: intervals[index],
    judged_segments: 2,
    segments: [fast, slow, few],
    slowest: [{ ...slow, name: "High Road", road_class: "primary", length_m: 300 }],
  };
}

export function createDay(id: number): SegmentDay {
  const road = roads.find((entry) => entry.id === id)!;
  return {
    version: info.version,
    id,
    name: road.name,
    road_class: road.road_class,
    oneway: false,
    length_m: road.length_m,
    free_flow_kmh: road.problem ? null : 40,
    problem: road.problem,
    intervals: road.problem
      ? []
      : times.map((time, index) => {
          const enough = index > 0;
          return {
            time,
            status: enough ? "speed" : "few_vehicles",
            vehicles: spread(enough ? 180 : 3, 9),
            speed_kmh: enough ? spread(12.3, 1.4) : spread(null, null),
            speed_ratio: enough ? 0.31 : null,
            queue_vehicles: spread(6.2, 0.5),
            waiting_seconds: enough ? 31 : null,
          };
        }),
  };
}

export const notLoaded = () =>
  Response.json(
    { error: { message: "Simulated traffic has not been loaded" } },
    { status: 503 },
  );

/** Answers every request of the page. */
export async function respond(url: string): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  const path = pathname.replace("/api/v1/simulation/", "");
  if (path === "info") return Response.json(info);
  if (path === "roads") return Response.json({ version: info.version, roads });
  if (path === "network") return Response.json(createState(searchParams.get("time")!));
  if (path.startsWith("segments/")) {
    return Response.json(createDay(Number(path.replace("segments/", ""))));
  }
  return respondToOthers(url);
}
