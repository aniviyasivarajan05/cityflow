import { expect, test } from "vitest";
import { getPaddedTicks } from "./axis";

test.each([
  { values: [32.5, 36, 36, 36, 26.8], ticks: [25, 30, 35, 40] },
  { values: [20, 20], ticks: [19, 20, 21] },
  { values: [-3.2, null, 2], ticks: [-4, -2, 0, 2, 4] },
])("leaves space around $values", ({ values, ticks }) => {
  expect(getPaddedTicks(values)).toEqual(ticks);
});

test("has no ticks without values", () => {
  expect(getPaddedTicks([null, null])).toBeUndefined();
});
