import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { info, plan } from "@/test/route-fixtures";
import { RouteMap } from "./route-map";

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, (event: object) => void>,
  data: {} as Record<string, { features: { properties: Record<string, unknown> }[] }>,
  zoom: 13,
  canvas: { style: { cursor: "" } },
  addSource: vi.fn((id: string) => {
    map.data[id] = { features: [] };
  }),
  addLayer: vi.fn(),
  setFilter: vi.fn(),
  setPaintProperty: vi.fn(),
  fitBounds: vi.fn(),
  easeTo: vi.fn(),
  refreshTiles: vi.fn(),
  queryRenderedFeatures: vi.fn(),
  on(event: string, handler: (event: object) => void) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  getZoom: () => map.zoom,
  getSource: (id: string) =>
    map.data[id] && {
      setData: (data: (typeof map.data)[string]) => {
        map.data[id] = data;
      },
    },
  getStyle: () => ({ layers: [] }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createProps = (): ComponentProps<typeof RouteMap> => ({
  info,
  mode: "start",
  start: null,
  destination: null,
  plan: null,
  selected: 0,
  closed: [],
  focus: null,
  onPick: vi.fn(),
  onCloseRoad: vi.fn(),
  onReady: vi.fn(),
});
const getValues = (source: string, property: string) =>
  map.data[source].features.map(({ properties }) => properties[property]);
const event = { point: { x: 10, y: 10 }, lngLat: { lat: 10.5, lng: 76.2 } };

beforeEach(() => {
  vi.clearAllMocks();
  map.data = {};
  map.zoom = 13;
});

afterEach(cleanup);

test("draws numbered routes with patterns, places and gates", () => {
  const props = createProps();
  const place = { latitude: 10.53, longitude: 76.21, label: "Here" };
  render(<RouteMap {...props} plan={plan} selected={1} start={place} destination={place} />);

  expect(getValues("routes", "index")).toEqual([0, 1]);
  expect(getValues("routes", "selected")).toEqual([false, true]);
  expect(getValues("marks", "text")).toEqual(["!", "1", "2", "A", "B"]);
  const layers = map.addLayer.mock.calls.map(([layer]) => layer);
  const patterns = [0, 1, 2].map((index) =>
    String(layers.find(({ id }) => id === `route-${index}`).paint["line-dasharray"]),
  );
  expect(new Set(patterns).size).toBe(3);
  expect(map.fitBounds.mock.calls[0][0]).toEqual([
    [76.2, 10.53],
    [76.22, 10.54],
  ]);
});

test("keeps the view when a road is closed and shows the original route", () => {
  const props = createProps();
  const { rerender } = render(<RouteMap {...props} plan={plan} />);
  const closed = [{ id: 1001, name: "Palace Road" }];
  const changed = { ...plan, original: plan.routes[0], routes: [plan.routes[1]] };
  rerender(<RouteMap {...props} plan={changed} closed={closed} />);

  expect(getValues("routes", "index")).toEqual([-1, 0]);
  expect(map.setFilter).toHaveBeenLastCalledWith("road-closed", [
    "in",
    ["get", "id"],
    ["literal", [1001]],
  ]);
  expect(map.fitBounds).toHaveBeenCalledTimes(1);
});

test("picks places anywhere, but closes only roads", () => {
  const props = createProps();
  const { rerender } = render(<RouteMap {...props} />);
  act(() => map.handlers["click"](event));
  expect(props.onPick).toHaveBeenCalledWith({ latitude: 10.5, longitude: 76.2 });

  rerender(<RouteMap {...props} mode="close" />);
  map.queryRenderedFeatures.mockReturnValue([]);
  act(() => map.handlers["click"](event));
  expect(props.onCloseRoad).not.toHaveBeenCalled();

  map.queryRenderedFeatures.mockReturnValue([{ properties: { id: 7, name: "Lake Road" } }]);
  act(() => map.handlers["mousemove"](event));
  expect(screen.getByText("Lake Road")).toBeTruthy();
  act(() => map.handlers["click"](event));
  expect(props.onCloseRoad).toHaveBeenCalledWith({ id: 7, name: "Lake Road" });
  expect(props.onPick).toHaveBeenCalledTimes(1);
});

test("says that small roads need a closer view to be closed", () => {
  map.zoom = 11;
  render(<RouteMap {...createProps()} mode="close" />);
  expect(screen.getByText("Zoom in to close local and service roads.")).toBeTruthy();
});

test("requests failed road tiles again", () => {
  render(<RouteMap {...createProps()} />);
  const canonical = { z: 12, x: 1, y: 2 };
  act(() => map.handlers["error"]({ sourceId: "roads", tile: { tileID: { canonical } } }));
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(map.refreshTiles).toHaveBeenCalledWith("roads", [canonical]);
  expect(screen.queryByRole("alert")).toBeNull();
});
