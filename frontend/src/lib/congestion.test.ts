import { expect, test } from "vitest";
import { getStep } from "./analytics";
import { getLevelName, LEVELS, RATIO_STEPS } from "./congestion";

test("the levels come from the shared definition, slowest first", () => {
  expect(LEVELS.map(({ key, from_ratio }) => [key, from_ratio])).toEqual([
    ["severe", 0],
    ["congested", 0.5],
    ["slow", 0.7],
    ["free", 0.85],
  ]);
  // Only the limit of 70% was analysed.
  expect(LEVELS.filter(({ basis }) => basis === "analysed").map(({ key }) => key)).toEqual([
    "slow",
  ]);
});

test("a speed exactly at a limit belongs to the faster level", () => {
  expect([0.4999, 0.5, 0.6999, 0.7, 0.8499, 0.85, 1.1].map(getLevelName)).toEqual([
    "Severe",
    "Congested",
    "Congested",
    "Slow",
    "Slow",
    "Free",
    "Free",
  ]);
});

test("steps name the level and its range, and slower roads are wider", () => {
  expect(RATIO_STEPS.map(({ label }) => label)).toEqual([
    "Severe, below 50%",
    "Congested, 50 to 70%",
    "Slow, 70 to 85%",
    "Free, 85 to 95%",
    "Free, 95% or more",
  ]);
  const widths = RATIO_STEPS.map(({ width }) => width);
  expect(widths).toEqual(widths.toSorted((a, b) => b - a));
  expect(getStep(RATIO_STEPS, 0.7).label).toBe("Slow, 70 to 85%");
});
