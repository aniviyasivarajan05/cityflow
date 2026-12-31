import { act, cleanup, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { alerts, createDetails, points, simulatedAlert } from "@/test/alert-fixtures";
import { AlertMap, getNextAlert, groupByPlace } from "./alert-map";

type Collection = { features: { geometry: { type: string }; properties: object }[] };
const map = vi.hoisted(() => ({
  handlers: {} as Record<string, (event: object) => void>,
  data: {} as Record<string, Collection>,
  visible: true,
  canvas: { style: { cursor: "" } },
  addSource: vi.fn((id: string, { data }: { data: Collection }) => {
    map.data[id] = data;
  }),
  addLayer: vi.fn(),
  easeTo: vi.fn(),
  queryRenderedFeatures: vi.fn(),
  on(event: string, handler: (event: object) => void) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  project: ([longitude]: [number, number]) => ({ x: (longitude + 122) * 100, y: 0 }),
  getSource: (id: string) =>
    map.data[id] && { setData: (data: Collection) => (map.data[id] = data) },
  getStyle: () => ({ layers: [{ id: "names", type: "symbol" }] }),
  getBounds: () => ({ contains: () => map.visible }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createProps = (): ComponentProps<typeof AlertMap> => ({
  source: "historical_replay",
  points,
  details: null,
  selected: null,
  onSelect: vi.fn(),
});
const places = groupByPlace(points);
const point = (event: string, keys: string[], x = 10) => {
  map.queryRenderedFeatures.mockReturnValue(keys.map((key) => ({ properties: { key } })));
  act(() => map.handlers[event]({ point: { x, y: 0 } }));
};

beforeEach(() => {
  vi.clearAllMocks();
  map.data = {};
  map.visible = true;
});

afterEach(cleanup);

test("alerts at one place share a mark with the highest severity", () => {
  expect(places.map(({ alerts, severity, fault }) => [alerts.length, severity, fault])).toEqual([
    [11, "medium", false],
    [1, "low", true],
  ]);
  const mixed = groupByPlace([points[1], { ...points[0], longitude: -121.95, severity: "high" }]);
  expect(mixed).toHaveLength(1);
  expect([mixed[0].severity, mixed[0].fault]).toEqual(["high", false]);
});

test("repeated clicks step through all alerts of a place", () => {
  const { alerts } = places[0];
  expect(getNextAlert(places[0], null)).toBe(alerts[0]);
  expect(getNextAlert(places[0], alerts[0].id)).toBe(alerts[1]);
  expect(getNextAlert(places[0], alerts[10].id)).toBe(alerts[0]);
});

test("size shows the severity and a hollow mark a sensor fault", () => {
  render(<AlertMap {...createProps()} />);
  const properties = map.data["alert-places"].features.map((feature) => feature.properties);
  expect(properties).toEqual([
    { key: places[0].key, fault: false, radius: 6 },
    { key: places[1].key, fault: true, radius: 4 },
  ]);
});

test("a click selects the nearest place, also after another selection", () => {
  const props = createProps();
  const { rerender } = render(<AlertMap {...props} />);
  const keys = places.map(({ key }) => key);
  point("click", keys, 9.9);
  expect(props.onSelect).toHaveBeenLastCalledWith("alert-1");
  rerender(<AlertMap {...props} selected="alert-1" />);
  point("click", keys, 9.9);
  expect(props.onSelect).toHaveBeenLastCalledWith("alert-3");
  point("click", keys, 5);
  expect(props.onSelect).toHaveBeenLastCalledWith("alert-2");
  point("click", []);
  expect(props.onSelect).toHaveBeenCalledTimes(3);
});

test("describes the place near the pointer in words", () => {
  render(<AlertMap {...createProps()} />);
  point("mousemove", [places[0].key]);
  expect(screen.getByText("11")).toBeTruthy();
  expect(screen.getByText("highest severity")).toBeTruthy();
  point("mousemove", [places[1].key]);
  expect(screen.getByText("Stuck sensor")).toBeTruthy();
  act(() => map.handlers["mouseout"]({}));
  expect(screen.queryByText("Stuck sensor")).toBeNull();
});

test("marks the places of the selected alert and moves to them", () => {
  const props = createProps();
  const { rerender } = render(<AlertMap {...props} details={createDetails(alerts[0])} />);
  expect(map.data["alert-sites"].features.map(({ geometry }) => geometry.type)).toEqual(["Point"]);
  expect(map.easeTo).not.toHaveBeenCalled();
  map.visible = false;
  rerender(<AlertMap {...props} details={createDetails(simulatedAlert)} />);
  expect(map.data["alert-sites"].features.map(({ geometry }) => geometry.type)).toEqual([
    "LineString",
    "LineString",
    "Point",
  ]);
  expect(map.easeTo).toHaveBeenCalledWith({ center: [76.21, 10.52] });
});
