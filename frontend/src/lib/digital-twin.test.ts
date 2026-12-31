import { expect, test } from "vitest";
import { createDetails, twinInfo, twinRoads } from "@/test/twin-fixtures";
import {
  describeDirection,
  estimateMinutes,
  formatChange,
  formatWhole,
  getRoadStyle,
  groupStreets,
  listTimes,
} from "./digital-twin";

const [ring, , highRoad] = twinRoads;
const [more, unclear, closed, fewer] = createDetails().results!.segments;

test("names directions by the compass", () => {
  expect(describeDirection(highRoad, "forward")).toBe("Only towards the north");
  expect(describeDirection(highRoad, "backward")).toBe("Only towards the south");
  expect(describeDirection(highRoad, "both")).toBe("Both directions");
  expect(describeDirection(ring, "both")).toBe("One-way road");
});

test("groups the parts of a street", () => {
  expect([...groupStreets(twinRoads)].map(([name, parts]) => [name, parts.length])).toEqual([
    ["High Road", 1],
    ["Swaraj Round", 2],
  ]);
});

test("lists quarters of an hour", () => {
  expect(listTimes("16:45", "17:15")).toEqual(["16:45", "17:00", "17:15"]);
});

test("estimates the time with the warm-up and the time after the window", () => {
  const times = {
    closure_start: "17:00",
    closure_end: "18:00",
    window_start: "17:00",
    window_end: "18:00",
  };
  expect(estimateMinutes(twinInfo, { ...times, level: "standard" })).toBe(5);
  expect(estimateMinutes(twinInfo, { ...times, level: "busy_centre" })).toBeNull();
});

test("shows the sign of a change", () => {
  expect(formatChange(12.34)).toBe("+12.3");
  expect(formatChange(-1234.4, formatWhole)).toBe("−1,234");
  expect(formatChange(-0.01)).toBe("0.0");
});

test("draws changes with a kind of their own, not only a colour", () => {
  expect(getRoadStyle(more, "difference", 1)).toMatchObject({ kind: "more", width: 7 });
  expect(getRoadStyle(fewer, "difference", 1)).toMatchObject({ kind: "fewer", width: 4.5 });
  expect(getRoadStyle(unclear, "difference", 1).kind).toBe("unclear");
  expect(getRoadStyle(undefined, "difference", 1).kind).toBe("none");
});

test("draws busier roads wider, by vehicles per hour", () => {
  expect(getRoadStyle(more, "before", 1).width).toBe(7);
  expect(getRoadStyle(more, "before", 2).width).toBe(5.5);
  expect(getRoadStyle(closed, "after", 1).kind).toBe("none");
});
