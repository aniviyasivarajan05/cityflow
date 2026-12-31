import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { Map as MapLibreMap } from "maplibre-gl";
import type { ComponentProps, ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { junctions, roads, summary } from "@/test/network-fixtures";
import { NetworkMap } from "./network-map";

const map = vi.hoisted(() => ({
  handlers: {} as Record<string, (event: object) => void>,
  sources: {} as Record<string, { setData: () => void }>,
  zoom: 11,
  canvas: { style: { cursor: "" } },
  addSource: vi.fn((id: string) => {
    map.sources[id] = { setData: vi.fn() };
  }),
  addLayer: vi.fn(),
  hasImage: () => true,
  setFilter: vi.fn(),
  setPaintProperty: vi.fn(),
  refreshTiles: vi.fn(),
  fitBounds: vi.fn(),
  easeTo: vi.fn(),
  queryRenderedFeatures: vi.fn(),
  on(event: string, handler: (event: object) => void) {
    this.handlers[event] = handler;
  },
  off: vi.fn(),
  getZoom: () => map.zoom,
  getSource: (id: string) => map.sources[id],
  getStyle: () => ({ layers: [{ id: "names", type: "symbol" }] }),
  getCanvas: () => map.canvas,
  getContainer: () => ({ clientWidth: 400, clientHeight: 400 }),
}));

vi.mock("@/components/base-map", () => ({
  BaseMap: ({ children }: { children: (map: MapLibreMap) => ReactNode }) =>
    children(map as unknown as MapLibreMap),
}));

const createProps = (): ComponentProps<typeof NetworkMap> => ({
  summary,
  groups: ["primary", "local"],
  coloring: "class",
  segmentId: null,
  road: null,
  junctions: junctions.junctions,
  junctionId: null,
  onSelectSegment: vi.fn(),
  onSelectJunction: vi.fn(),
});

/** The filter that a layer has now. */
const getFilter = (layer: string) =>
  JSON.stringify(map.setFilter.mock.calls.findLast(([id]) => id === layer)?.[1]);
const pointer = { point: { x: 10, y: 10 } };

beforeEach(() => {
  vi.clearAllMocks();
  map.sources = {};
  map.zoom = 11;
});

afterEach(cleanup);

test("loads tiles of the stored version once", () => {
  const props = createProps();
  const { rerender } = render(<NetworkMap {...props} />);
  rerender(<NetworkMap {...props} groups={["local"]} />);

  const tiles = map.addSource.mock.calls.filter(([id]) => id === "roads");
  expect(tiles).toHaveLength(1);
  expect(JSON.stringify(tiles[0])).toContain("/api/v1/network/tiles/{z}/{x}/{y}.mvt?v=abc-1");
  expect(getFilter("road-solid")).toBe('["in",["get","road_group"],["literal",["local"]]]');
});

test("draws assumed speeds and excluded roads in a layer of their own", () => {
  const props = createProps();
  const { rerender } = render(<NetworkMap {...props} />);
  expect(getFilter("road-dashed")).toBe('["boolean",false]');

  rerender(<NetworkMap {...props} coloring="speed" />);
  expect(getFilter("road-solid")).toContain('["!",["get","speed_assumed"]]');
  expect(getFilter("road-dashed")).toContain('["!",["!",["get","speed_assumed"]]]');
  rerender(<NetworkMap {...props} coloring="routing" />);
  expect(getFilter("road-dashed")).toContain('["!",["get","routable"]]');
});

test("highlights and shows the selected road, segment and junction", () => {
  const props = createProps();
  const { rerender } = render(<NetworkMap {...props} />);
  rerender(<NetworkMap {...props} road={roads[0]} segmentId={1000} />);

  expect(getFilter("road-highlight")).toBe('["==",["get","name"],"High Road"]');
  expect(getFilter("segment-selected")).toBe('["==",["get","id"],1000]');
  expect(map.fitBounds.mock.calls[0][0]).toEqual([
    [76.2, 10.5],
    [76.3, 10.6],
  ]);

  rerender(<NetworkMap {...props} junctionId={12} />);
  expect(map.easeTo).toHaveBeenCalledWith({ center: [76.2344, 10.5276], zoom: 15 });
});

test("describes and selects roads and junctions near the pointer", () => {
  const props = createProps();
  render(<NetworkMap {...props} />);
  map.queryRenderedFeatures.mockImplementation((_, { layers }) =>
    layers.includes("road-solid")
      ? [{ properties: { id: 7, road_class: "trunk_link" } }]
      : [],
  );
  act(() => map.handlers["mousemove"](pointer));
  expect(screen.getByText("Trunk link road")).toBeTruthy();
  expect(screen.getByText("Unnamed road")).toBeTruthy();
  act(() => map.handlers["click"](pointer));
  expect(props.onSelectSegment).toHaveBeenCalledWith(7);

  act(() => map.handlers["movestart"]({}));
  expect(screen.queryByText("Unnamed road")).toBeNull();

  map.queryRenderedFeatures.mockImplementation(() => [{ properties: { id: 11, rank: 1 } }]);
  act(() => map.handlers["click"](pointer));
  expect(props.onSelectJunction).toHaveBeenCalledWith(11);
});

test("says that small roads need a closer view", () => {
  const props = createProps();
  const { rerender } = render(<NetworkMap {...props} />);
  const hint = "Zoom in to see local and service roads.";
  expect(screen.getByText(hint)).toBeTruthy();

  rerender(<NetworkMap {...props} groups={["primary"]} />);
  expect(screen.queryByText(hint)).toBeNull();
  rerender(<NetworkMap {...props} />);
  map.zoom = 12;
  act(() => map.handlers["zoomend"]({}));
  expect(screen.queryByText(hint)).toBeNull();
});

test("requests failed tiles again", () => {
  render(<NetworkMap {...createProps()} />);
  act(() => map.handlers["error"]({ sourceId: "openmaptiles" }));
  expect(screen.queryByRole("alert")).toBeNull();
  const canonical = { x: 1, y: 2, z: 11 };
  act(() => map.handlers["error"]({ sourceId: "roads", tile: { tileID: { canonical } } }));
  expect(screen.getByRole("alert").textContent).toContain("could not be loaded");

  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(map.refreshTiles).toHaveBeenCalledWith("roads", [canonical]);
  expect(screen.queryByRole("alert")).toBeNull();
});
