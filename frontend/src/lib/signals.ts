import { get } from "@/lib/api";
import type { Difference } from "@/lib/digital-twin";
import { formatDecimal, formatNumber } from "@/lib/format";
import type { Spread } from "@/lib/simulation";

export type SignalKind = "mapped" | "guessed" | "hypothetical";
export type PlanKind = "default" | "fixed" | "actuated" | "max_pressure";
export type Scope = "mapped" | "hypothetical";
export type Verdict = "better" | "worse" | "not_clear";

export interface ListedSignal {
  signal: string;
  kind: "mapped" | "guessed";
  mapped_points: number;
  longitude: number;
  latitude: number;
  roads: string[];
}

export interface Rule {
  key: string;
  label: string;
  value: unknown;
  unit: string;
  source: string;
}

export interface SignalCase {
  key: string;
  label: string;
  description: string;
  start: string;
  end: string;
}

export interface JunctionApproach {
  approach: string;
  name: string;
  /** Side from which the road reaches the junction. */
  side: string;
  lanes: number;
  crossing_m: number;
  /** Phases with green, counted from 0. */
  phases: number[];
  peak_vehicles: number;
}

export interface SignalJunction {
  key: string;
  name: string;
  kind: SignalKind;
  reason: string;
  longitude: number;
  latitude: number;
  phases: number;
  approaches: JunctionApproach[];
}

export interface SignalOverview {
  version: string;
  program: string;
  /** The roads or the simulated weekday have changed since. */
  outdated: boolean;
  generated_at: string;
  inventory: { signals: ListedSignal[]; crossings: number; mapped_crossings: number };
  junctions: SignalJunction[];
  cases: SignalCase[];
  rules: Rule[];
  design: Rule[];
  tuning_seeds: number[];
  comparison_seeds: number[];
  need_detectors: PlanKind[];
  simulation_minutes: number;
}

export interface PlanTiming {
  junction: string;
  plan: PlanKind;
  shortest: number[];
  longest: number[];
  /** Empty for plans without fixed times. */
  green: number[];
  cycle: number | null;
  /** Greens in the simulated hour, by phase. */
  greens: {
    mean: number | null;
    shortest: number | null;
    longest: number | null;
    count: number;
  }[];
  /** Phase, start and length in seconds, within the first minutes of one repetition. */
  example: [number, number, number][];
}

export type AreaFigure =
  | "travel_with_unfinished_s"
  | "travel_s"
  | "delay_s"
  | "distance_m"
  | "queue_m"
  | "not_completed"
  | "trips"
  | "teleported"
  | "gridlock_minutes";

export type ApproachFigure =
  | "wait_s"
  | "longest_wait_s"
  | "queue"
  | "longest_queue"
  | "stops"
  | "vehicles";

export type ApproachResult = {
  junction: string;
  approach: string;
} & Record<ApproachFigure, Difference>;

export interface PlanResult {
  plan: PlanKind;
  verdict: Verdict;
  area: Record<AreaFigure, Difference>;
  /** Average travel time compared with the other plans. */
  against: Partial<Record<PlanKind, Difference>>;
  longer_queues: {
    junction_id: number;
    roads: string[];
    change: Spread;
    clear: boolean;
    seeds: number;
  }[];
  approaches: ApproachResult[];
}

export interface SignalComparison {
  version: string;
  outdated: boolean;
  case: string;
  scope: Scope;
  timings: PlanTiming[];
  plans: PlanResult[];
}

const BASE = "/api/v1/signals";

export const getOverview = () => get<SignalOverview>(`${BASE}/overview`, "junctions");
/** The query is the case and the scope, for example "evening:mapped". */
export const getComparison = (query: string) => {
  const [name, scope] = query.split(":");
  const search = new URLSearchParams({ case: name, scope });
  return get<SignalComparison>(`${BASE}/comparison?${search}`, "plans");
};

export const KIND_LABELS: Record<SignalKind, string> = {
  mapped: "Mapped signal",
  guessed: "Guessed signal",
  hypothetical: "Hypothetical signal",
};

export const KIND_NOTES: Record<SignalKind, string> = {
  mapped: "The position is mapped in OpenStreetMap. The timing is unknown.",
  guessed: "Added by the network tool. No signal is mapped here.",
  hypothetical: "No signal is known here. It exists only in this comparison.",
};

export const PLAN_LABELS: Record<PlanKind, string> = {
  default: "Default plan",
  fixed: "Fixed plan",
  actuated: "Vehicle-actuated",
  max_pressure: "Max-pressure",
};

export const SCOPE_LABELS: Record<Scope, string> = {
  mapped: "Mapped signals",
  hypothetical: "Hypothetical signals",
};

/** What the plans of a group are compared with. */
export const REFERENCE_LABELS: Record<Scope, string> = {
  mapped: "Default plan",
  hypothetical: "No signal",
};

export const getScope = (kind: SignalKind): Scope =>
  kind === "hypothetical" ? "hypothetical" : "mapped";

export const describeUnclear = (seeds: number) =>
  `Not clear with ${seeds} ${seeds === 1 ? "repetition" : "repetitions"}`;

export const VERDICT_LABELS: Record<Exclude<Verdict, "not_clear">, string> = {
  better: "Clearly shorter",
  worse: "Clearly longer",
};

/** Whether a plan changed the travel time, in words. */
export const describeVerdict = ({ verdict, area }: Pick<PlanResult, "verdict" | "area">) =>
  verdict === "not_clear"
    ? describeUnclear(area.travel_with_unfinished_s.seeds)
    : VERDICT_LABELS[verdict];

const joinNames = (names: string[]) =>
  names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];

/** One sentence on the travel time in the whole area. */
export function summarisePlans(plans: PlanResult[], scope: Scope): string {
  const name = (verdict: Verdict) =>
    plans.filter((plan) => plan.verdict === verdict).map(({ plan }) => PLAN_LABELS[plan]);
  const [better, worse] = [name("better"), name("worse")];
  const reference = scope === "mapped" ? "the default plan" : "the junctions without signals";
  const parts = [];
  if (better.length === 0) parts.push(`No plan is clearly better than ${reference}.`);
  else {
    parts.push(`Clearly shorter travel times than with ${reference}: ${joinNames(better)}.`);
  }
  if (worse.length > 0) parts.push(`Clearly longer travel times: ${joinNames(worse)}.`);
  return parts.join(" ");
}

/** Green, change of phase and red of a cycle, for the diagram. */
export interface PhaseBar {
  phase: number;
  start: number;
  seconds: number;
}

/** The greens one after the other, from the fixed plan or from the simulated average. */
export function getCycleBars(timing: PlanTiming, changeSeconds: number): PhaseBar[] {
  const greens =
    timing.green.length > 0 ? timing.green : timing.greens.map(({ mean }) => mean ?? 0);
  let start = 0;
  return greens.map((seconds, phase) => {
    const bar = { phase, start, seconds };
    start += seconds + changeSeconds;
    return bar;
  });
}

export const formatSeconds = (value: number) => `${formatNumber(Math.round(value))} s`;

/** For example "24.5 s, from 13 to 60 s". */
export function describeGreen({ mean, shortest, longest }: PlanTiming["greens"][number]): string {
  if (mean === null) return "No green in the simulated hour";
  if (shortest === longest) return formatSeconds(mean);
  return `${formatDecimal(mean)} s, from ${shortest} to ${longest} s`;
}

/** Only these phases have green for an approach, for example "Phases 1 and 3". */
export const describePhases = (phases: number[]) =>
  `${phases.length === 1 ? "Phase" : "Phases"} ${joinNames(phases.map((phase) => String(phase + 1)))}`;

export const getRule = (rules: Rule[], key: string) =>
  Number(rules.find((rule) => rule.key === key)?.value ?? 0);
