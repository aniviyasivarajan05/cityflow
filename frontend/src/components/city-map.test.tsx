import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { city } from "@/test/fixtures";
import { CityMap } from "./city-map";

type Handler = (event?: { tile?: object }) => void;

const { maps, FakeMap } = vi.hoisted(() => {
  const maps: FakeMap[] = [];
  class FakeMap {
    handlers: Record<string, Handler> = {};
    remove = vi.fn();
    addControl = vi.fn();
    zoomIn = vi.fn();
    zoomOut = vi.fn();
    easeTo = vi.fn();
    getLayer = vi.fn();
    constructor(readonly options: { center: number[]; style: string }) {
      maps.push(this);
    }
    on(event: string, handler: Handler) {
      this.handlers[event] = handler;
    }
    once(event: string, handler: Handler) {
      this.on(event, handler);
    }
  }
  return { maps, FakeMap };
});

vi.mock("maplibre-gl", () => ({
  Map: FakeMap,
  Marker: class {
    setLngLat = () => this;
    addTo = () => this;
  },
  ScaleControl: class {},
  setWorkerUrl: vi.fn(),
}));

async function renderMap() {
  const view = render(<CityMap city={city} />);
  await vi.waitFor(() => expect(maps).toHaveLength(1));
  return view;
}

beforeEach(() => {
  maps.length = 0;
});

afterEach(cleanup);

test("centres on the city and removes the loading message once a tile arrives", async () => {
  const { unmount } = await renderMap();

  expect(maps[0].options.center).toEqual([76.2144, 10.5276]);
  expect(screen.getByText("Loading map…")).toBeTruthy();

  act(() => maps[0].handlers["sourcedata"]({}));
  expect(screen.getByText("Loading map…")).toBeTruthy();

  act(() => maps[0].handlers["sourcedata"]({ tile: {} }));
  expect(screen.queryByText("Loading map…")).toBeNull();

  unmount();
  expect(maps[0].remove).toHaveBeenCalled();
});

test("keeps the layers of the map below the page header", async () => {
  const { container } = await renderMap();
  // MapLibre gives its layers a z-index of up to 99999, which must not leave the map.
  expect(container.querySelector(".isolate [inert]")).toBeTruthy();
});

test("shows a fallback when the style fails and creates a new map on retry", async () => {
  await renderMap();

  act(() => maps[0].handlers["error"]());
  expect(screen.getByText("Map unavailable")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Reload map" }));
  await vi.waitFor(() => expect(maps).toHaveLength(2));
  expect(maps[0].remove).toHaveBeenCalled();
});

test("keeps the map when a single tile fails", async () => {
  await renderMap();

  act(() => {
    maps[0].handlers["style.load"]();
    maps[0].handlers["error"]();
    maps[0].handlers["sourcedata"]({ tile: {} });
  });
  expect(screen.queryByText("Map unavailable")).toBeNull();
});

test("controls zoom and return to the city", async () => {
  await renderMap();
  expect(screen.queryByRole("button", { name: "Zoom in" })).toBeNull();
  act(() => maps[0].handlers["sourcedata"]({ tile: {} }));

  fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
  fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
  fireEvent.click(screen.getByRole("button", { name: "Reset to city" }));

  expect(maps[0].zoomIn).toHaveBeenCalled();
  expect(maps[0].zoomOut).toHaveBeenCalled();
  expect(maps[0].easeTo).toHaveBeenCalledWith(
    expect.objectContaining({ center: [76.2144, 10.5276] }),
  );
});
