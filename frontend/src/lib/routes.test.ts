import { expect, test } from "vitest";
import {
  createQuery,
  formatChange,
  formatDistance,
  formatDuration,
  formatEmissions,
  getLineBounds,
} from "./routes";

const place = { latitude: 10.5, longitude: 76.2, label: "Here" };

test("creates a query once both places are known", () => {
  expect(createQuery(place, null, "fastest", [])).toBeNull();
  const closed = [
    { id: 1, name: "A" },
    { id: 2, name: "B" },
  ];
  expect(createQuery(place, place, "shortest", closed)).toBe(
    "start_latitude=10.500000&start_longitude=76.200000&destination_latitude=10.500000" +
      "&destination_longitude=76.200000&objective=shortest&closed=1&closed=2",
  );
});

test("formats values without false precision", () => {
  expect(formatDistance(446)).toBe("450 m");
  expect(formatDistance(2960)).toBe("3.0 km");
  expect(formatDuration(20)).toBe("< 1 min");
  expect(formatDuration(290)).toBe("5 min");
  expect(formatDuration(3900)).toBe("1 h 5 min");
  expect(formatEmissions(476)).toBe("480 g");
  expect(formatEmissions(1234)).toBe("1.23 kg");
});

test("states changes with their sign", () => {
  expect(formatChange(420, 300, "min")).toBe("+2.0 min");
  expect(formatChange(2600, 3000, "km")).toBe("−0.4 km");
  expect(formatChange(522, 480, "g")).toBe("+40 g");
  expect(formatChange(301, 300, "min")).toBe("No change");
});

test("finds the area of several lines", () => {
  expect(
    getLineBounds([
      [
        [1, 5],
        [2, 6],
      ],
      [[0, 7]],
    ]),
  ).toEqual({ west: 0, south: 5, east: 2, north: 7 });
});
