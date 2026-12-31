import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import type { RouteMap } from "@/components/routes/route-map";
import { Sidebar } from "@/components/sidebar";
import { TopBar } from "@/components/top-bar";
import { respond } from "@/test/route-fixtures";
import RoutesPage from "./page";

type MapProps = Parameters<typeof RouteMap>[0];
const map = vi.hoisted(() => ({ props: {} as MapProps }));

vi.mock("next/navigation", () => ({ usePathname: () => "/routes" }));
// The map needs WebGL and is covered by its own test.
vi.mock("@/components/routes/route-map", () => ({
  RouteMap: (props: MapProps) => {
    map.props = props;
    return <p>Map content</p>;
  },
}));

const fetchMock = vi.fn(respond);

async function renderPage() {
  render(
    <CityProvider>
      <TopBar />
      <Sidebar />
      <RoutesPage />
    </CityProvider>,
  );
  await screen.findByText("Map content");
}

const getField = (name: string) => screen.getByRole<HTMLInputElement>("combobox", { name });
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

async function planOnMap() {
  await renderPage();
  act(() => map.props.onPick({ latitude: 10.53, longitude: 76.21 }));
  act(() => map.props.onPick({ latitude: 10.54, longitude: 76.2 }));
  await screen.findByRole("table");
}

/** The parameters of the latest route request. */
function getRequest(): URLSearchParams {
  const urls = fetchMock.mock.calls.map(([url]) => new URL(url));
  return urls.findLast(({ pathname }) => pathname === "/api/v1/routes")!.searchParams;
}
const getRow = (name: RegExp) => screen.getByRole("row", { name });

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("starts with an explanation and the note on live traffic", async () => {
  await renderPage();

  const link = screen.getByRole("link", { name: "Route Planner" });
  expect(link.getAttribute("aria-current")).toBe("page");
  expect((await screen.findAllByText("Thrissur")).length).toBeGreaterThan(0);
  expect(screen.getByText(/^Choose a start and a destination/)).toBeTruthy();
  expect(screen.getByText("Times are estimates without live traffic.")).toBeTruthy();
  expect(screen.getByText(/estimate for comparison only, for an average petrol car/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Test Data Book" })).toBeTruthy();
});

test("chooses places by road name with the keyboard", async () => {
  await renderPage();
  const start = getField("Start");
  fireEvent.change(start, { target: { value: "high" } });
  const option = await screen.findByRole("option", { name: /^High Road/ });
  expect(start.getAttribute("aria-activedescendant")).toBe(option.id);

  fireEvent.keyDown(start, { key: "ArrowDown" });
  fireEvent.keyDown(start, { key: "Enter" });
  expect(start.value).toBe("High Road");
  expect(screen.queryByRole("option")).toBeNull();
  expect(map.props.start).toMatchObject({ latitude: 10.53, longitude: 76.21 });
  expect(map.props.mode).toBe("destination");

  fireEvent.change(start, { target: { value: "unknown" } });
  expect(await screen.findByText("No road with this name")).toBeTruthy();
  fireEvent.keyDown(start, { key: "Escape" });
  expect(start.value).toBe("High Road");
});

test("chooses places on the map, compares routes and shows directions", async () => {
  await planOnMap();

  expect(getField("Start").value).toBe("10.5300° N, 76.2100° E");
  expect(getRow(/^1 /).textContent).toBe("15 min3.0 km480 g");
  expect(getRow(/^2 /).textContent).toBe("27 min3.4 km1.23 kg");
  expect(screen.getByText(/speeds are assumed on 41% of the way/)).toBeTruthy();
  expect(screen.getByText("Turn left onto Palace Road")).toBeTruthy();

  fireEvent.click(screen.getByRole("radio", { name: "2" }));
  expect(map.props.selected).toBe(1);
  expect(screen.getByText("Head east on High Road")).toBeTruthy();
  expect(screen.getByText(/Shares 25% with route 1/)).toBeTruthy();
  expect(screen.getByText(/^Passes 1 gate that may be closed/)).toBeTruthy();

  click("Shortest");
  await vi.waitFor(() => expect(getRequest().get("objective")).toBe("shortest"));
});

test("swaps and clears the places", async () => {
  await planOnMap();
  click("Swap start and destination");
  expect(getField("Start").value).toBe("10.5400° N, 76.2000° E");
  await vi.waitFor(() => expect(getRequest().get("start_latitude")).toBe("10.540000"));

  click("Clear destination");
  expect(map.props.destination).toBeNull();
  expect(map.props.plan).toBeNull();
  expect(document.activeElement).toBe(getField("Destination"));

  click("Clear all");
  expect(getField("Start").value).toBe("");
  expect(screen.getByText(/^Choose a start and a destination/)).toBeTruthy();
});

test("closes a road and compares with the original route", async () => {
  await planOnMap();
  // The road of the start stays open.
  expect(screen.queryByRole("button", { name: /^Close High Road/ })).toBeNull();
  click("Close Palace Road, step 2");

  const change = await screen.findByRole("row", { name: /^Change, route 1/ });
  expect(change.textContent).toBe("Change, route 1+2.0 min+0.4 km+750 g");
  expect(getRequest().getAll("closed")).toEqual(["1001"]);
  expect(map.props.closed).toEqual([{ id: 1001, name: "Palace Road" }]);
  expect(screen.getByText(/^No other route is different enough/)).toBeTruthy();

  act(() => map.props.onCloseRoad({ id: 7, name: "Lake Road" }));
  act(() => map.props.onCloseRoad({ id: 7, name: "Lake Road" }));
  await vi.waitFor(() => expect(getRequest().getAll("closed")).toEqual(["1001", "7"]));

  click("Open Palace Road again");
  await vi.waitFor(() => expect(getRequest().getAll("closed")).toEqual(["7"]));
  click("Open all");
  await vi.waitFor(() => expect(screen.queryByRole("row", { name: /^Change/ })).toBeNull());
});

test("sets places at the centre of the map without a pointer", async () => {
  await renderPage();
  const getCenter = () => ({ lat: 10.52, lng: 76.22 });
  act(() => map.props.onReady({ getCenter } as Parameters<MapProps["onReady"]>[0]));
  click("Use the centre of the map");
  expect(getField("Start").value).toBe("10.5200° N, 76.2200° E");
  expect(map.props.mode).toBe("destination");
});

test("shows a step on the map", async () => {
  await planOnMap();
  click(/^Turn left onto Palace Road/);
  expect(map.props.focus).toEqual({ latitude: 10.54, longitude: 76.21 });
});

test("explains why there is no route and tries again", async () => {
  const message = "The destination cannot be reached.";
  let fails = true;
  fetchMock.mockImplementation(async (url) =>
    fails && url.includes("/routes?")
      ? Response.json({ error: { code: "not_found", message } }, { status: 404 })
      : respond(url),
  );
  await renderPage();
  act(() => map.props.onPick({ latitude: 10.53, longitude: 76.21 }));
  act(() => map.props.onPick({ latitude: 10.54, longitude: 76.2 }));
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(message)).toBeTruthy();

  fails = false;
  click("Plan again");
  expect(await screen.findByRole("table")).toBeTruthy();
});

test("says when the planner is unavailable", async () => {
  fetchMock.mockImplementation(async (url) => {
    if (url.includes("/routes")) throw new TypeError("offline");
    return respond(url);
  });
  render(
    <CityProvider>
      <RoutesPage />
    </CityProvider>,
  );
  expect(await screen.findByText("Route planner unavailable")).toBeTruthy();
  fetchMock.mockImplementation(respond);
  click("Try again");
  expect(await screen.findByText("Map content")).toBeTruthy();
});
