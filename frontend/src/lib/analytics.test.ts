import { expect, test } from "vitest";
import {
  CONGESTION_STEPS,
  formatPeriod,
  getStep,
  SPEED_RATIO_STEPS,
  toQuery,
} from "@/lib/analytics";
import { dataset } from "@/test/analytics-fixtures";

test("a value on a boundary belongs to the higher step", () => {
  expect(getStep(SPEED_RATIO_STEPS, 0.7999).label).toBe("Below 80%");
  expect(getStep(SPEED_RATIO_STEPS, 0.8).label).toBe("80 to 85%");
  expect(getStep(SPEED_RATIO_STEPS, 1.02).label).toBe("95% or more");
  expect(getStep(CONGESTION_STEPS, 0).label).toBe("Below 2%");
});

test("the period names one or two years", () => {
  expect(formatPeriod(dataset)).toBe("January to June 2017");
  expect(formatPeriod({ ...dataset, first_date: "2016-12-01" })).toBe(
    "December 2016 to June 2017",
  );
});

test("a query leaves out dates that are not set", () => {
  expect(toQuery({ dayType: "all" })).toBe("day_type=all");
  expect(toQuery({ dayType: "weekday", endDate: "2017-02-01" })).toBe(
    "day_type=weekday&end_date=2017-02-01",
  );
});
