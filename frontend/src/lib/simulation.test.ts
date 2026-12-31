import { expect, test } from "vitest";
import { getStep } from "@/lib/analytics";
import {
  findSlowestTime,
  formatMinutes,
  formatSpread,
  formatValue,
  listNamedRoads,
  RATIO_STEPS,
  toMinutes,
} from "@/lib/simulation";
import { info, roads } from "@/test/simulation-fixtures";

test("finds the slowest time and ignores times without a speed", () => {
  expect(findSlowestTime(info.intervals)).toBe(2);
  const empty = { ...info.intervals[0], speed_kmh: { mean: null, sd: null } };
  expect(findSlowestTime([empty, info.intervals[1]])).toBe(1);
  expect(findSlowestTime([empty])).toBe(0);
});

test("converts times", () => {
  expect(toMinutes("09:15")).toBe(555);
  expect(formatMinutes(555)).toBe("09:15");
});

test("shows the spread only if there is one", () => {
  expect(formatSpread({ mean: 18.24, sd: 0.91 })).toBe("18.2 ± 0.9");
  expect(formatSpread({ mean: 18.24, sd: null })).toBe("18.2");
  expect(formatSpread({ mean: null, sd: null })).toBe("Not available");
});

test("shows nested values of the configuration", () => {
  expect(formatValue({ two_wheeler: [60, 2.5], car: "fast" })).toBe(
    "two wheeler: 60, 2.5; car: fast",
  );
  expect(formatValue([0.028, 90000, 76.21457])).toBe("0.028, 90,000, 76.21457");
});

test("names each road once, by its longest segment with a result", () => {
  expect(listNamedRoads(roads).map(({ id }) => id)).toEqual([2000, 1001]);
});

test("slower steps are drawn wider", () => {
  const widths = RATIO_STEPS.map(({ width }) => width);
  expect(widths).toEqual(widths.toSorted((a, b) => b - a));
  expect(getStep(RATIO_STEPS, 0.7).label).toBe("70 to 85%");
});
