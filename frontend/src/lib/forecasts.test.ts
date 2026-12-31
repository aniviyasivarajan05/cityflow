import { expect, test } from "vitest";
import { findOnDate, toLocalTimes } from "./forecasts";

const times = toLocalTimes(
  ["2017-06-13T04:30:00Z", "2017-06-14T00:00:00Z", "2017-06-14T06:30:00Z"],
  "America/Los_Angeles",
);

test("assigns times to local days", () => {
  expect(times.map(({ date, clock }) => `${date} ${clock}`)).toEqual([
    "2017-06-12 21:30",
    "2017-06-13 17:00",
    "2017-06-13 23:30",
  ]);
});

test("finds the nearest clock time of a day", () => {
  expect(findOnDate(times, "2017-06-13", "21:30")?.clock).toBe("23:30");
  expect(findOnDate(times, "2017-06-12", "08:00")?.clock).toBe("21:30");
  expect(findOnDate(times, "2017-06-11", "08:00")).toBeUndefined();
});
