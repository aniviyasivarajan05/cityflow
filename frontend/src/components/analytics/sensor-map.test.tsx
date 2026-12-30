import { act, cleanup, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { sensors } from "@/test/analytics-fixtures";
import { SensorMap } from "./sensor-map";

type Handler = (event: { point: { x: number; y: number } }) => void;

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, Handler>,
  source: undefined as { setData: ReturnType<typeof vi.fn> } | undefined,
  canvas: { style: { cursor: "" } },
  addSource: vi.fn(),
  addLayer: vi.fn(),
  setPaintProperty: vi.fn(),
  queryRenderedFeatures: vi.fn(),
  on(event: string, handler: Handler) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  getSource: () => map.source,
  getStyle: () => ({ layers: [{ id: "roads", type: "line" }, { id: "names", type: "symbol" }] }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
  project: ([x, y]: [number, number]) => ({ x, y }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createFeature = (id: string, x: number) => ({
  properties: { id },
  geometry: { coordinates: [x, 0] },
});

beforeEach(() => {
  vi.clearAllMocks();
  map.source = undefined;
});

afterEach(cleanup);

test("adds every sensor below the place names", () => {
  render(<SensorMap sensors={sensors} selected="1" onSelect={vi.fn()} />);

  const [, { data }] = map.addSource.mock.calls[0];
  expect(data.features).toHaveLength(sensors.length);
  expect(map.addLayer).toHaveBeenCalledWith(expect.anything(), "names");
});

test("updates the sensors without adding them again", () => {
  const { rerender } = render(
    <SensorMap sensors={sensors} selected="1" onSelect={vi.fn()} />,
  );
  map.source = { setData: vi.fn() };
  rerender(<SensorMap sensors={sensors.slice(1)} selected="2" onSelect={vi.fn()} />);

  expect(map.source.setData).toHaveBeenCalledOnce();
  expect(map.addSource).toHaveBeenCalledOnce();
});

test("describes and selects the sensor closest to the pointer", () => {
  const onSelect = vi.fn();
  render(<SensorMap sensors={sensors} selected="1" onSelect={onSelect} />);
  map.queryRenderedFeatures.mockImplementation(() => [
    createFeature("1", 20),
    createFeature("2", 12),
  ]);

  const event = { point: { x: 10, y: 0 } };
  act(() => map.handlers["mousemove"](event));
  expect(screen.getByText("Sensor 2, Freeway 101 north")).toBeTruthy();
  expect(screen.getByText("63.6%")).toBeTruthy();

  act(() => map.handlers["click"](event));
  expect(onSelect).toHaveBeenCalledWith("2");
});

test("says when a sensor has too little data", () => {
  render(<SensorMap sensors={sensors} selected="1" onSelect={vi.fn()} />);
  map.queryRenderedFeatures.mockImplementation(() => [createFeature("4", 0)]);

  act(() => map.handlers["mousemove"]({ point: { x: 0, y: 0 } }));
  expect(screen.getByText("Too little data")).toBeTruthy();
});
