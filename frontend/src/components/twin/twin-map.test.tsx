import { act, cleanup, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createDetails, twinRoads } from "@/test/twin-fixtures";
import { TwinLegend, TwinMap } from "./twin-map";

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, (event: object) => void>,
  source: null as { setData: (data: unknown) => void } | null,
  data: { features: [] as { properties: Record<string, unknown> }[] },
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
  getBounds: () => ({ contains: () => false }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createProps = (): ComponentProps<typeof TwinMap> => ({
  roads: twinRoads,
  closures: [{ segment_id: 2000, direction: "both" }],
  view: "difference",
  segments: createDetails().results!.segments,
  hours: 1,
  highlighted: null,
  onPick: vi.fn(),
});
const event = { point: { x: 10, y: 10 } };
const pointAt = (id: number) => {
  map.queryRenderedFeatures.mockReturnValue([{ properties: { id } }]);
  act(() => map.handlers["mousemove"](event));
};
const getClosed = () =>
  map.setFilter.mock.calls.findLast(([layer]) => layer === "twin-closed")![1][2][1];

beforeEach(() => {
  vi.clearAllMocks();
  map.source = null;
});

afterEach(cleanup);

test("marks more, fewer and unclear changes", () => {
  render(<TwinMap {...createProps()} />);
  expect(map.data.features.map(({ properties }) => properties.kind)).toEqual([
    "more",
    "unclear",
    "fewer",
    "fewer",
  ]);
  const fewer = map.addLayer.mock.calls.find(([layer]) => layer.id === "twin-fewer")![0];
  expect(fewer.paint["line-dasharray"]).toBeTruthy();
});

test("draws closed roads except in the view without the closure", () => {
  const { rerender } = render(<TwinMap {...createProps()} />);
  expect(getClosed()).toEqual([2000]);
  rerender(<TwinMap {...createProps()} view="before" />);
  expect(getClosed()).toEqual([]);
});

test("describes the road near the pointer in words", () => {
  const { rerender } = render(<TwinMap {...createProps()} />);
  pointAt(1000);
  expect(screen.getByText("+300")).toBeTruthy();
  pointAt(1001);
  expect(screen.getByText("vehicles per hour, within random variation")).toBeTruthy();
  rerender(<TwinMap {...createProps()} view="edit" />);
  pointAt(2000);
  expect(screen.getByText("click to open")).toBeTruthy();
});

test("reports clicks and moves to a road from a list", () => {
  const props = createProps();
  render(<TwinMap {...props} highlighted={1000} />);
  expect(map.easeTo).toHaveBeenCalled();
  map.queryRenderedFeatures.mockReturnValue([{ properties: { id: 3000 } }]);
  act(() => map.handlers["click"](event));
  expect(props.onPick).toHaveBeenCalledWith(3000);
});

test("the legend explains line styles in words", () => {
  render(<TwinLegend view="difference" />);
  for (const text of ["More, solid line", "Fewer, dashed line", "No clear change", "Closed"]) {
    expect(screen.getByText(text)).toBeTruthy();
  }
});
