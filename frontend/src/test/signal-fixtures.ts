import type { Difference } from "@/lib/digital-twin";
import type {
  ApproachResult,
  PlanKind,
  PlanResult,
  PlanTiming,
  Scope,
  SignalComparison,
  SignalJunction,
  SignalOverview,
  Verdict,
} from "@/lib/signals";
import { respond as respondToOthers } from "@/test/fixtures";

export const createDifference = (
  before: number,
  after: number,
  clear = false,
  seeds = 5,
): Difference => ({
  before: { mean: before, sd: 2 },
  after: { mean: after, sd: 3 },
  change: { mean: after - before, sd: 1.5 },
  clear,
  seeds,
});

const createJunction = (
  key: string,
  name: string,
  kind: SignalJunction["kind"],
): SignalJunction => ({
  key,
  name,
  kind,
  reason: `Reason for ${name}.`,
  longitude: 76.21,
  latitude: 10.52,
  phases: 2,
  approaches: [
    {
      approach: `${key}-a`,
      name: "Swaraj Round",
      side: "west",
      lanes: 2,
      crossing_m: 7,
      phases: [1],
      peak_vehicles: 1194,
    },
    {
      approach: `${key}-b`,
      name: "Shornur Road",
      side: "north",
      lanes: 1,
      crossing_m: 7,
      phases: [0],
      peak_vehicles: 205,
    },
  ],
});

const rule = (key: string, label: string, value: unknown, unit = "seconds") => ({
  key,
  label,
  value,
  unit,
  source: `Source of ${label}`,
});

export const overview: SignalOverview = {
  version: "sig123",
  program: "Eclipse SUMO 1.29.0",
  outdated: false,
  generated_at: "2026-01-02T03:04:05Z",
  inventory: {
    signals: [
      {
        signal: "1",
        kind: "mapped",
        mapped_points: 1,
        longitude: 76.21,
        latitude: 10.52,
        roads: ["Swaraj Round"],
      },
      {
        signal: "2",
        kind: "guessed",
        mapped_points: 0,
        longitude: 76.22,
        latitude: 10.523,
        roads: ["College Road"],
      },
    ],
    crossings: 78,
    mapped_crossings: 22,
  },
  junctions: [
    createJunction("north", "Round north", "mapped"),
    createJunction("west", "M.G. Road west", "hypothetical"),
  ],
  cases: [
    {
      key: "evening",
      label: "Evening peak",
      description: "Standard demand in the evening",
      start: "17:00",
      end: "18:00",
    },
    {
      key: "quiet",
      label: "Quieter period",
      description: "Standard demand in the afternoon",
      start: "14:00",
      end: "15:00",
    },
  ],
  rules: [rule("amber_s", "Amber", 3), rule("all_red_s", "All red", 2)],
  design: [
    rule("reach_m", "Length of an approach", 120, "metres"),
    rule("units", "Passenger car units", { car: 1, bus: 3 }, "units"),
  ],
  tuning_seeds: [101, 102],
  comparison_seeds: [111, 112, 113, 114, 115],
  need_detectors: ["default", "actuated", "max_pressure"],
  simulation_minutes: 60,
};

const createTiming = (junction: string, plan: PlanKind): PlanTiming => ({
  junction,
  plan,
  shortest: [13, 13],
  longest: [60, 60],
  green: plan === "fixed" ? [15, 30] : [],
  cycle: plan === "fixed" ? 55 : null,
  greens:
    plan === "fixed"
      ? [15, 30].map((s) => ({ mean: s, shortest: s, longest: s, count: 65 }))
      : [
          { mean: 16.4, shortest: 13, longest: 40, count: 60 },
          { mean: 33.2, shortest: 13, longest: 60, count: 60 },
        ],
  example: [[0, 3, 15]],
});

const createApproach = (junction: string, approach: string): ApproachResult => ({
  junction,
  approach,
  wait_s: createDifference(20.5, 12.5, true),
  longest_wait_s: createDifference(90, 85),
  queue: createDifference(4, 3),
  longest_queue: createDifference(20, 18),
  stops: createDifference(0.85, 0.65),
  vehicles: createDifference(1190, 1191),
});

export const createPlan = (
  plan: PlanKind,
  verdict: Verdict,
  junction = "north",
): PlanResult => {
  const travel = { better: 280, worse: 330, not_clear: 303 }[verdict];
  const same = createDifference(10, 10);
  return {
    plan,
    verdict,
    area: {
      travel_with_unfinished_s: createDifference(300, travel, verdict !== "not_clear"),
      travel_s: createDifference(290, travel - 10),
      delay_s: createDifference(90, 85),
      distance_m: createDifference(2500, 2501),
      queue_m: createDifference(1500, 1400),
      not_completed: same,
      trips: same,
      teleported: same,
      gridlock_minutes: createDifference(0, 0),
    },
    against: {},
    longer_queues: [
      { ...createDifference(1, 9, true), junction_id: 10, roads: ["High Road"] },
      { ...createDifference(1, 5), junction_id: 11, roads: ["Unclear Road"] },
    ],
    approaches: [`${junction}-a`, `${junction}-b`].map((approach) =>
      createApproach(junction, approach),
    ),
  };
};

export function createComparison(name: string, scope: Scope): SignalComparison {
  const junction = scope === "mapped" ? "north" : "west";
  const kinds: PlanKind[] = ["fixed", "actuated", "max_pressure"];
  return {
    version: overview.version,
    outdated: false,
    case: name,
    scope,
    timings: (scope === "mapped" ? (["default", ...kinds] as const) : kinds).map((plan) =>
      createTiming(junction, plan),
    ),
    plans: [
      createPlan("fixed", "better", junction),
      createPlan("actuated", "not_clear", junction),
      createPlan("max_pressure", "worse", junction),
    ],
  };
}

export const notLoaded = () =>
  Response.json(
    { error: { message: "The comparison of signals has not been loaded" } },
    { status: 503 },
  );

export async function respond(url: string): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  if (pathname === "/api/v1/signals/overview") return Response.json(overview);
  if (pathname === "/api/v1/signals/comparison") {
    return Response.json(
      createComparison(searchParams.get("case")!, searchParams.get("scope") as Scope),
    );
  }
  return respondToOthers(url);
}
