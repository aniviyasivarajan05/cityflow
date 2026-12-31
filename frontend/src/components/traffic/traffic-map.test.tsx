import { act, cleanup, render, screen, within } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createState, info, roads } from "@/test/simulation-fixtures";
import { TrafficLegend, TrafficMap } from "./traffic-map";

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, (event: object) => void>,
  source: null as { setData: (data: unknown) => void } | null,
  data: { features: [] as { properties: Record<string, unknown> }[] },
  visible: true,
  canvas: { style: { cursor: "" } },
  addSource: vi.fn(() => {
    map.source = { setData: (data) => (map.data = data as typeof map.data) };
  }),
  addLayer: vi.fn(),
  setFilter: vi.fn(),
  easeTo: vi.fn(),
  queryRenderedFeatures: vi.fn(),
  on(event: string, handler: (event: object) => void) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  getSource: () => map.source,
  getStyle: () => ({ layers: [{ id: "names", type: "symbol" }] }),
  getBounds: () => ({ contains: () => map.visible }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createProps = (): ComponentProps<typeof TrafficMap> => ({
  area: info.area,
  roads,
  segments: createState("08:30").segments,
  selected: null,
  onSelect: vi.fn(),
});
const pointer = { point: { x: 10, y: 10 } };
const pointAt = (id: number) => {
  map.queryRenderedFeatures.mockReturnValue([{ properties: { id } }]);
  act(() => map.handlers["mousemove"](pointer));
};

beforeEach(() => {
  vi.clearAllMocks();
  map.source = null;
  map.visible = true;
});

afterEach(cleanup);

test("separates free-flowing roads from those with too few vehicles or no result", () => {
  render(<TrafficMap {...createProps()} />);
  expect(map.data.features.map(({ properties }) => properties)).toEqual([
    { id: 1000, status: "speed", ratio: 0.97 },
    { id: 1001, status: "speed", ratio: 0.31 },
    { id: 2000, status: "few_vehicles", ratio: 1 },
    { id: 3000, status: "none", ratio: 1 },
  ]);
  const layers = Object.fromEntries(
    map.addLayer.mock.calls.map(([layer, before]) => [layer.id, { ...layer, before }]),
  );
  expect(layers["traffic-few"].paint["line-dasharray"]).toBeTruthy();
  expect(layers["traffic-none"].paint["line-dasharray"]).toBeTruthy();
  expect(layers["traffic-speed"].paint["line-dasharray"]).toBeUndefined();
  // Slower roads are wider, and place names stay above all roads.
  expect(JSON.stringify(layers["traffic-speed"].paint["line-width"])).toContain(
    '["step",["get","ratio"],7,0.5,5.5,0.7,4,0.85,3,0.95,2.5]',
  );
  expect(layers["traffic-speed"].before).toBe("names");
});

test("adds the roads once and only changes their values", () => {
  const props = createProps();
  const { rerender } = render(<TrafficMap {...props} />);
  rerender(<TrafficMap {...props} segments={[]} />);
  expect(map.addSource).toHaveBeenCalledTimes(1);
  expect(map.data.features.every(({ properties }) => properties.status === "none")).toBe(true);
});

test("describes the road near the pointer in words", () => {
  render(<TrafficMap {...createProps()} />);
  pointAt(1001);
  expect(screen.getByText("12.3 km/h, 31% of free flow, severe")).toBeTruthy();
  pointAt(2000);
  expect(screen.getByText("Too few vehicles")).toBeTruthy();
  pointAt(3000);
  expect(screen.getByText("Unnamed road")).toBeTruthy();
  expect(screen.getByText("No result")).toBeTruthy();
});

test("selects roads and moves to those outside the view", () => {
  const props = createProps();
  const { rerender } = render(<TrafficMap {...props} />);
  map.queryRenderedFeatures.mockReturnValue([{ properties: { id: 1001 } }]);
  act(() => map.handlers["click"](pointer));
  expect(props.onSelect).toHaveBeenCalledWith(1001);

  rerender(<TrafficMap {...props} selected={1001} />);
  expect(map.setFilter).toHaveBeenLastCalledWith("traffic-selected", [
    "==",
    ["get", "id"],
    1001,
  ]);
  expect(map.easeTo).not.toHaveBeenCalled();
  map.visible = false;
  rerender(<TrafficMap {...props} selected={2000} />);
  expect(map.easeTo).toHaveBeenCalledWith({ center: [76.212, 10.521] });
});

test("the legend names every kind of line", () => {
  render(<TrafficLegend fewVehicles={5} />);
  const items = within(screen.getByRole("list")).getAllByRole("listitem");
  expect(items).toHaveLength(7);
  expect(items[5].textContent).toBe("Too few vehicles (under 5 in 15 minutes)");
});
