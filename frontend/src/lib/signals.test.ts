import { expect, test } from "vitest";
import { createComparison, createPlan, overview } from "@/test/signal-fixtures";
import {
  describeGreen,
  describePhases,
  describeVerdict,
  getCycleBars,
  getRule,
  summarisePlans,
} from "./signals";

test("says when no plan is clearly better", () => {
  const plans = [createPlan("fixed", "not_clear"), createPlan("max_pressure", "worse")];
  expect(summarisePlans(plans, "mapped")).toBe(
    "No plan is clearly better than the default plan. Clearly longer travel times: Max-pressure.",
  );
  expect(summarisePlans(plans, "hypothetical")).toContain("the junctions without signals");
});

test("names all plans that are clearly better", () => {
  const plans = [createPlan("fixed", "better"), createPlan("actuated", "better")];
  expect(summarisePlans(plans, "mapped")).toBe(
    "Clearly shorter travel times than with the default plan: Fixed plan and Vehicle-actuated.",
  );
});

test("describes an uncertain result with the number of repetitions", () => {
  expect(describeVerdict(createPlan("fixed", "not_clear"))).toBe(
    "Not clear with 5 repetitions",
  );
  expect(describeVerdict(createPlan("fixed", "worse"))).toBe("Clearly longer");
});

test("puts the phases of a cycle one after the other", () => {
  const [adaptive, fixed] = createComparison("evening", "mapped").timings;
  expect(getCycleBars(fixed, 5)).toEqual([
    { phase: 0, start: 0, seconds: 15 },
    { phase: 1, start: 20, seconds: 30 },
  ]);
  // Plans without fixed times use the average greens of the simulation.
  expect(getCycleBars(adaptive, 5)[1]).toEqual({ phase: 1, start: 21.4, seconds: 33.2 });
});

test("describes greens, phases and rules", () => {
  expect(describeGreen({ mean: 24.5, shortest: 13, longest: 60, count: 40 })).toBe(
    "24.5 s, from 13 to 60 s",
  );
  expect(describeGreen({ mean: 15, shortest: 15, longest: 15, count: 40 })).toBe("15 s");
  expect(describeGreen({ mean: null, shortest: null, longest: null, count: 0 })).toBe(
    "No green in the simulated hour",
  );
  expect(describePhases([0])).toBe("Phase 1");
  expect(describePhases([0, 2])).toBe("Phases 1 and 3");
  expect(getRule(overview.rules, "all_red_s")).toBe(2);
});
