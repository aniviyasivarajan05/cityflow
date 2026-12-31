import { expect, test } from "vitest";
import {
  CONGESTION_STEPS,
  formatPeriod,
  getStep,
  toQuery,
} from "@/lib/analytics";
import { dataset } from "@/test/analytics-fixtures";

test("a value on a boundary belongs to the higher step", () => {
  expect(getStep(CONGESTION_STEPS, 0.0999).label).toBe("2 to 10%");
  expect(getStep(CONGESTION_STEPS, 0.1).label).toBe("10 to 20%");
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
