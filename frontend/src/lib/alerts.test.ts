import { expect, test } from "vitest";
import { findDateProblem } from "@/components/incidents/alert-filters";
import { getAxis, getTicks } from "@/components/incidents/alert-plot";
import {
  formatAlertDay,
  formatAlertTimes,
  formatDuration,
  NO_FILTERS,
  toAlertQuery,
} from "@/lib/alerts";
import { alerts, createAlert, createDetails, simulatedAlert } from "@/test/alert-fixtures";

const ZONE = "America/Los_Angeles";

test("a query leaves out empty filters and those of the other source", () => {
  const filters = {
    ...NO_FILTERS,
    kind: "sudden_drop" as const,
    startDate: "2017-06-01",
    simulatedDay: "201",
  };
  expect(toAlertQuery("historical_replay", filters)).toBe(
    "source=historical_replay&kind=sudden_drop&start_date=2017-06-01",
  );
  expect(toAlertQuery("simulated", filters)).toBe(
    "source=simulated&kind=sudden_drop&simulated_day=201",
  );
});

test("times are local to the data, and an end on another day is written in full", () => {
  expect(formatAlertDay(alerts[0], ZONE)).toBe("Thursday 1 June 2017");
  expect(formatAlertTimes(alerts[0], ZONE)).toBe("17:00 to 17:45");
  const long = createAlert(1, { ended_at: "2017-06-02T08:30:00Z" });
  expect(formatAlertTimes(long, ZONE)).toBe("17:00 to Fri 2 Jun, 01:30");
  expect(formatAlertDay(simulatedAlert, null)).toBe("Simulated day 201");
  expect(formatAlertTimes(simulatedAlert, null)).toBe("09:10 to 09:55");
});

test("durations are written with hours and minutes", () => {
  expect([0, 1, 45, 60, 200].map(formatDuration)).toEqual([
    "0 minutes",
    "1 minute",
    "45 minutes",
    "1 hour",
    "3 hours 20 minutes",
  ]);
});

test("dates must lie inside the data and in order", () => {
  const range = { first_date: "2017-05-25", last_date: "2017-06-30" };
  const check = (startDate: string, endDate: string) =>
    findDateProblem({ startDate, endDate }, range);
  expect(check("", "")).toBeNull();
  expect(check("2017-06-01", "2017-06-01")).toBeNull();
  expect(check("2017-06-02", "2017-06-01")).toContain("must not be after");
  expect(check("2016-06-02", "")).toContain("Choose dates");
  expect(findDateProblem({ startDate: "x", endDate: "" }, { first_date: null, last_date: null })).toBeNull();
});

test("the chart uses whole clock times of the place of the data", () => {
  const { toAxis, format } = getAxis(createDetails(alerts[0]));
  const start = toAxis("2017-06-01T23:40:00Z", null);
  expect(getTicks(start, start + 120, format).map(format)).toEqual([
    "17:00",
    "17:30",
    "18:00",
    "18:30",
  ]);
  const simulated = getAxis(createDetails(simulatedAlert));
  expect(getTicks(360, 1305, simulated.format).map(simulated.format)).toEqual([
    "06:00",
    "09:00",
    "12:00",
    "15:00",
    "18:00",
    "21:00",
  ]);
});
