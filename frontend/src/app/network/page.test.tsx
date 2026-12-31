import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import type { NetworkMap } from "@/components/network/network-map";
import { TopBar } from "@/components/top-bar";
import { junctions, respond, roads, summary } from "@/test/network-fixtures";
import RoadNetworkPage from "./page";

type MapProps = Parameters<typeof NetworkMap>[0];
const map = vi.hoisted(() => ({ props: {} as MapProps }));

vi.mock("next/navigation", () => ({ usePathname: () => "/network" }));
// The map needs WebGL and is covered by its own test.
vi.mock("@/components/network/network-map", async (load) => ({
  ...(await load<object>()),
  NetworkMap: (props: MapProps) => {
    map.props = props;
    return <button onClick={() => props.onSelectSegment(2000)}>Road on the map</button>;
  },
}));

const fetchMock = vi.fn(respond);

async function renderPage() {
  render(
    <CityProvider>
      <TopBar />
      <RoadNetworkPage />
    </CityProvider>,
  );
  await screen.findByText("Road on the map");
}

const getPanel = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);
const getRow = (label: string) => getPanel("Road segment").getByText(label).closest("div")!.textContent;
const search = (text: string) =>
  fireEvent.change(screen.getByLabelText("Search roads by name"), {
    target: { value: text },
  });

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the city, the data date, key figures and the licence", async () => {
  await renderPage();

  expect((await screen.findAllByText("Thrissur")).length).toBeGreaterThan(0);
  expect(screen.getByText(/OpenStreetMap data from Friday 2 January 2026/)).toBeTruthy();
  const figures = within(screen.getByRole("region", { name: "Key figures" }));
  for (const value of ["200", "1,200", "300", "20%"]) {
    expect(figures.getByText(value)).toBeTruthy();
  }
  const licence = screen.getByRole<HTMLAnchorElement>("link", {
    name: "Open Database Licence",
  });
  expect(licence.href).toBe(summary.source.licence_url);
  expect(screen.getByText("© OpenStreetMap contributors")).toBeTruthy();
});

test("lists lengths, mapped shares and excluded roads", async () => {
  await renderPage();

  expect(
    getPanel("Length by road class").getByRole("row", {
      name: "Residential road 150.0 km 75.0%",
    }),
  ).toBeTruthy();
  expect(getPanel("Mapped and assumed values").getByText("30% mapped")).toBeTruthy();
  const routing = getPanel("Routing network");
  expect(routing.getByText("95%")).toBeTruthy();
  expect(routing.getByRole("row", { name: /^Not connected.* 10\.0 km$/ })).toBeTruthy();
  expect(routing.getByRole("row", { name: /^Not stored: no public.* 2\.5 km$/ })).toBeTruthy();
});

test("marks assumed values of a road found by its name", async () => {
  await renderPage();
  expect(screen.getByText(/^Select a road on the map/)).toBeTruthy();

  search("high");
  fireEvent.click(await screen.findByRole("button", { name: /^High Road/ }));

  await screen.findByText("Primary road, SH 1");
  expect(getRow("Direction")).toBe("DirectionOne-wayMapped");
  expect(getRow("Lanes")).toBe("Lanes2Assumed");
  expect(getRow("Speed, not a legal limit")).toBe("Speed, not a legal limit50 km/hAssumed");
  expect(getRow("From")).toBe("FromTest Junction");
  expect(getRow("To")).toBe("ToDead end");
  expect(map.props.road?.name).toBe("High Road");
  expect(map.props.segmentId).toBe(1000);
  // The list closes, and the keyboard focus stays in the search.
  expect(screen.queryByRole("button", { name: /^High Road/ })).toBeNull();
  expect(document.activeElement).toBe(screen.getByLabelText("Search roads by name"));

  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(map.props.road).toBeNull();
  expect(screen.getByText(/^Select a road on the map/)).toBeTruthy();
});

test("says when the list of roads may not be complete", async () => {
  fetchMock.mockImplementation(async (url) =>
    url.includes("/network/roads")
      ? Response.json({
          roads: Array.from({ length: 8 }, (_, index) => ({
            ...roads[0],
            name: `Road ${index}`,
          })),
        })
      : respond(url),
  );
  await renderPage();
  search("road");
  expect(await screen.findByText("Best 8 matches")).toBeTruthy();
});

test("says when no road matches or the search fails", async () => {
  await renderPage();
  search("nothing");
  expect(await screen.findByText("No road with this name")).toBeTruthy();

  fetchMock.mockImplementation(async () => new Response(null, { status: 503 }));
  search("other");
  expect(await screen.findByText("The search is unavailable.")).toBeTruthy();
});

test("shows a road selected on the map", async () => {
  await renderPage();
  fireEvent.click(screen.getByText("Road on the map"));

  expect(await screen.findByText("Unnamed road")).toBeTruthy();
  expect(getRow("Speed limit")).toBe("Speed limit30 km/hMapped");
  expect(getRow("Lanes")).toBe("Lanes2Corrected");
  expect(screen.getByText(/OpenStreetMap has 4 lanes here/)).toBeTruthy();
});

test("highlights an important junction and explains the measure", async () => {
  await renderPage();
  const first = await screen.findByRole("button", { name: /Test Junction/ });
  expect(first.textContent).toContain("1.1 km north of the centre");
  expect(first.textContent).toContain("20.7%");
  expect(
    screen.getByRole("button", { name: /High Road, Palace Road/ }).textContent,
  ).toContain("2.2 km east of the centre");
  expect(screen.getByText(/not traffic volume/)).toBeTruthy();

  fireEvent.click(first);
  expect(map.props.junctionId).toBe(11);
  expect(first.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(first);
  expect(map.props.junctionId).toBeNull();
});

test("filters classes and shows the road of a search again", async () => {
  await renderPage();
  fireEvent.click(screen.getByRole("checkbox", { name: "Primary" }));
  expect(map.props.groups).not.toContain("primary");
  expect(map.props.groups).toContain("local");

  search("high");
  fireEvent.click(await screen.findByRole("button", { name: /^High Road/ }));
  expect(map.props.groups).toContain("primary");
});

test("explains the two colours of the speed source", async () => {
  await renderPage();
  expect(screen.queryByText("Speed assumed")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Speed source" }));

  expect(map.props.coloring).toBe("speed");
  expect(screen.getByText("Speed limit mapped")).toBeTruthy();
  expect(screen.getByText("Speed assumed")).toBeTruthy();
});

test("explains missing data and loads again on request", async () => {
  fetchMock.mockImplementation(async (url) =>
    url.includes("/network/summary")
      ? Response.json(
          { error: { message: "The road network has not been loaded" } },
          { status: 503 },
        )
      : respond(url),
  );
  render(
    <CityProvider>
      <RoadNetworkPage />
    </CityProvider>,
  );
  expect(screen.getByText("Loading road network…")).toBeTruthy();
  expect(await screen.findByText("The road network has not been loaded.")).toBeTruthy();

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Reload road network" }));
  expect(await screen.findByText("Road on the map")).toBeTruthy();
});

test("keeps the map when the junctions are unavailable or empty", async () => {
  fetchMock.mockImplementation(async (url) =>
    url.includes("/network/junctions")
      ? Response.json({ ...junctions, junctions: [] })
      : respond(url),
  );
  await renderPage();
  expect(await screen.findByText("The network has no important junctions.")).toBeTruthy();
  cleanup();

  fetchMock.mockImplementation(async (url) =>
    url.includes("/network/junctions") ? new Response(null, { status: 503 }) : respond(url),
  );
  await renderPage();
  expect(await screen.findByRole("alert")).toBeTruthy();
});
