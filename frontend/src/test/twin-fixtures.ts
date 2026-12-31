import type {
  Difference,
  Scenario,
  ScenarioDetails,
  ScenarioList,
  TwinInfo,
  TwinRoad,
} from "@/lib/digital-twin";

export const twinInfo: TwinInfo = {
  program: "Eclipse SUMO 1.29.0",
  version: "abc123",
  network_data_date: "2026-01-02T00:00:00Z",
  limits: {
    most_closed_roads: 3,
    shortest_closure_minutes: 15,
    longest_closure_minutes: 90,
    shortest_window_minutes: 30,
    longest_window_minutes: 90,
    earliest_time: "06:30",
    latest_time: "21:30",
    most_waiting: 10,
    time_limit_minutes: 30,
  },
  levels: [
    {
      key: "standard",
      label: "Standard",
      description: "The usual demand",
      centre_trips: 0,
      seconds_per_minute: 3,
    },
    {
      key: "busy_centre",
      label: "Busy centre",
      description: "More trips through the centre",
      centre_trips: 20000,
      seconds_per_minute: null,
    },
  ],
  seeds: 3,
  warm_up_minutes: 20,
  clearing_minutes: 20,
  informed_share: 0.7,
};

const createRoad = (
  id: number,
  name: string | null,
  directions: TwinRoad["directions"],
  end: [number, number],
): TwinRoad => ({
  id,
  name,
  road_class: "primary",
  length_m: 120,
  directions,
  geometry: { type: "LineString", coordinates: [[76.2, 10.5], end] },
});

export const twinRoads: TwinRoad[] = [
  createRoad(1000, "Swaraj Round", ["forward"], [76.201, 10.5]),
  createRoad(1001, "Swaraj Round", ["forward"], [76.202, 10.5]),
  createRoad(2000, "High Road", ["forward", "backward"], [76.2, 10.502]),
  createRoad(3000, null, ["forward", "backward"], [76.198, 10.5]),
];

export const createDifference = (
  before: number,
  after: number,
  clear = true,
): Difference => ({
  before: { mean: before, sd: 2 },
  after: { mean: after, sd: 3 },
  change: { mean: after - before, sd: 1 },
  clear,
  seeds: 3,
});

export const createScenarioRow = (values: Partial<Scenario> = {}): Scenario => ({
  id: "id-1",
  name: "Example: High Road closed",
  example: true,
  level: "standard",
  closures: [{ segment_id: 2000, direction: "both" }],
  closure_start: "17:00",
  closure_end: "18:00",
  window_start: "17:00",
  window_end: "18:00",
  state: "finished",
  cancel_requested: false,
  progress: 1,
  step: null,
  error: null,
  outdated: false,
  created_at: "2026-01-02T10:00:00Z",
  finished_at: "2026-01-02T10:05:00Z",
  seconds: 300,
  baseline_reused: false,
  ...values,
});

export const createDetails = (scenario = createScenarioRow()): ScenarioDetails => ({
  scenario,
  results:
    scenario.state !== "finished"
      ? null
      : {
          figures: {
            travel_s: createDifference(300, 340),
            delay_s: createDifference(100, 104, false),
            distance_m: createDifference(1500, 1600),
            travel_with_unfinished_s: createDifference(310, 380),
            queue_m: createDifference(900, 1200),
            standing: createDifference(110, 140),
            not_completed: createDifference(50, 420),
            trips: createDifference(7400, 7400, false),
            compared_trips: createDifference(6900, 6900, false),
            outcomes: {
              finished: createDifference(7350, 6980),
              unfinished: createDifference(48, 90),
              never_entered: createDifference(2, 0, false),
              cannot_start: createDifference(0, 150),
              cannot_reach: createDifference(0, 180),
            },
            problems: {
              teleported: createDifference(20, 60),
              overlaps: createDifference(5, 6, false),
              gridlock_minutes: createDifference(0, 0, false),
            },
          },
          gained: [1000],
          lost: [3000],
          junctions: [
            {
              junction_id: 7,
              roads: ["High Road", "Swaraj Round"],
              longitude: 76.2,
              latitude: 10.5,
              ...createDifference(10, 45),
            },
            {
              junction_id: 8,
              roads: ["College Road"],
              longitude: 76.21,
              latitude: 10.5,
              ...createDifference(20, 90, false),
            },
            {
              junction_id: 9,
              roads: ["Masjid Road"],
              longitude: 76.22,
              latitude: 10.5,
              ...createDifference(5, 65),
            },
          ],
          seeds: [1, 2, 3].map((seed) => ({
            seed,
            trips: 7400,
            not_completed_before: 50,
            not_completed_after: 420,
          })),
          isolated: { segments: [3000], length_m: 1200, share: 0.01 },
          ring_vehicles_per_hour: 1300,
          segments: [
            createChange(1000, 1200, 1500),
            createChange(1001, 500, 505, false),
            createChange(2000, 400, 0),
            createChange(3000, 200, 80),
          ],
        },
});

function createChange(id: number, before: number, after: number, clear = true) {
  return {
    id,
    vehicles_before: before,
    vehicles_after: after,
    vehicles_change_sd: 5,
    vehicles_clear: clear,
    speed_kmh_before: 20,
    speed_kmh_after: after === 0 ? null : 15,
    standing_before: 1,
    standing_after: 2,
  };
}

/** The state of the API during a test. */
export interface TwinServer extends ScenarioList {
  requests: { path: string; body: unknown }[];
  created: { reused: boolean; warning: string | null };
}

export const createServer = (values: Partial<TwinServer> = {}): TwinServer => ({
  version: twinInfo.version,
  worker: { state: "running" },
  scenarios: [createScenarioRow()],
  requests: [],
  created: { reused: false, warning: null },
  ...values,
});

export function respondTwin(server: TwinServer, url: string, options?: RequestInit): Response {
  const path = new URL(url).pathname.replace("/api/v1/digital-twin", "");
  const find = (id: string) => server.scenarios.find((row) => row.id === id)!;
  if (options?.method === "POST") {
    const body = options.body ? JSON.parse(String(options.body)) : null;
    server.requests.push({ path, body });
    const cancelled = /^\/scenarios\/(.+)\/cancel$/.exec(path)?.[1];
    if (cancelled) {
      server.scenarios = server.scenarios.map((row) =>
        row.id === cancelled ? { ...row, state: "cancelled" } : row,
      );
      return Response.json(find(cancelled));
    }
    const scenario = createScenarioRow({
      ...body,
      id: "id-new",
      example: false,
      state: "queued",
      progress: 0,
      seconds: null,
    });
    server.scenarios = [scenario, ...server.scenarios];
    return Response.json({ scenario, ...server.created }, { status: 201 });
  }
  if (path === "/info") return Response.json({ ...twinInfo, version: server.version });
  if (path === "/roads") return Response.json({ version: server.version, roads: twinRoads });
  if (path === "/scenarios") {
    return Response.json({
      version: server.version,
      worker: server.worker,
      scenarios: server.scenarios,
    });
  }
  if (path.startsWith("/scenarios/")) {
    return Response.json(createDetails(find(path.split("/")[2])));
  }
  return Response.json({ name: "Thrissur", timezone: "Asia/Kolkata" });
}
