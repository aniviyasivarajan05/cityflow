import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import type { TrafficMap } from "@/components/traffic/traffic-map";
import { navigation } from "@/config/navigation";
import { createState, info, notLoaded, respond } from "@/test/simulation-fixtures";
import CityTrafficPage from "./page";

type MapProps = Parameters<typeof TrafficMap>[0];
const map = vi.hoisted(() => ({ props: {} as MapProps }));

// The map needs WebGL and is covered by its own test.
vi.mock("@/components/traffic/traffic-map", async (load) => ({
  ...(await load<object>()),
  TrafficMap: (props: MapProps) => {
    map.props = props;
    return <button onClick={() => props.onSelect(3000)}>Road on the map</button>;
  },
}));

const fetchMock = vi.fn(respond);
const replace = (path: string, create: (url: URL) => Response) =>
  fetchMock.mockImplementation(async (url) =>
    url.includes(path) ? create(new URL(url)) : respond(url),
  );

async function renderPage() {
  const result = render(
    <CityProvider>
      <CityTrafficPage />
    </CityProvider>,
  );
  await screen.findByText("Road on the map");
  return result;
}

const getSlider = () => screen.getByRole<HTMLInputElement>("slider", { name: "Time" });
const moveSlider = (index: number) =>
  fireEvent.change(getSlider(), { target: { value: String(index) } });
const getPanel = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("is part of the navigation", () => {
  expect(navigation.map(({ href }) => href)).toContain("/city-traffic");
});

test("labels the traffic as simulated and never as measured now", async () => {
  const { container } = await renderPage();

  // Beside the title and in every panel with results
  expect(screen.getAllByText("Simulated traffic")).toHaveLength(4);
  expect(screen.getByText(/does not show measured traffic/)).toBeTruthy();
  fireEvent.click(within(getPanel("Slowest roads").getByRole("table")).getByRole("button"));
  await screen.findByText("Speed at 08:30");
  expect(container.textContent).not.toMatch(/\blive\b|\bcurrent|real[- ]time/i);
});

test("the label is visible while loading and after a failure", async () => {
  replace("/simulation/", notLoaded);
  render(<CityTrafficPage />);
  expect(screen.getByText("Simulated traffic")).toBeTruthy();
  expect(screen.getByText("Loading simulated traffic…")).toBeTruthy();
  expect(await screen.findByText("Simulated traffic has not been loaded.")).toBeTruthy();
  expect(screen.getByText("Simulated traffic")).toBeTruthy();

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Reload simulated traffic" }));
  expect(await screen.findByText("Road on the map")).toBeTruthy();
});

test("starts at the slowest time with key figures and their spread", async () => {
  await renderPage();
  expect(screen.getByText("08:30 to 08:45")).toBeTruthy();
  expect(getSlider().getAttribute("aria-valuetext")).toBe("08:30");
  const figures = within(screen.getByRole("region", { name: "Key figures" }));
  for (const text of ["18.2", "812", "95", "12.3%", "± 0.9 between repetitions"]) {
    expect(figures.getByText(text)).toBeTruthy();
  }
});

test("shows the state at the time chosen with the slider", async () => {
  await renderPage();
  moveSlider(0);
  expect(await screen.findByText("30.0")).toBeTruthy();
  expect(screen.getByText("08:00 to 08:15")).toBeTruthy();
  expect(fetchMock.mock.calls.some(([url]) => url.endsWith("network?time=08%3A00"))).toBe(true);
});

test("plays to the end of the day, pauses and starts again", async () => {
  await renderPage();
  moveSlider(1);
  await screen.findByText("24.0");
  vi.useFakeTimers();
  const step = () => act(() => vi.advanceTimersByTimeAsync(1000));

  fireEvent.click(screen.getByRole("button", { name: "Play" }));
  await step();
  expect(getSlider().value).toBe("2");
  fireEvent.click(screen.getByRole("button", { name: "Pause" }));
  await step();
  expect(getSlider().value).toBe("2");

  fireEvent.click(screen.getByRole("button", { name: "Play" }));
  await step();
  expect(getSlider().value).toBe("3");
  await step();
  expect(getSlider().value).toBe("3");

  fireEvent.click(screen.getByRole("button", { name: "Play" }));
  expect(getSlider().value).toBe("0");
  expect(screen.getByRole("button", { name: "Pause" })).toBeTruthy();
  // Moving the slider takes over from the playback.
  moveSlider(1);
  expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
});

test("shows the day of a road from the list of slowest roads", async () => {
  await renderPage();
  const panel = getPanel("Day of a road");
  expect(panel.getByText(/^Select a road on the map/)).toBeTruthy();

  const button = getPanel("Slowest roads").getByRole("button", { name: "High Road" });
  fireEvent.click(button);
  await panel.findByText("12.3 ± 1.4 km/h");
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(map.props.selected).toBe(1001);
  expect(panel.getByText("31%")).toBeTruthy();
  expect(panel.getByText("180.0 ± 9.0")).toBeTruthy();

  moveSlider(0);
  expect(await panel.findByText("Too few vehicles")).toBeTruthy();
  expect(panel.queryByText("31%")).toBeNull();
});

test("lists named roads with results once for the keyboard", async () => {
  await renderPage();
  const list = screen.getByRole<HTMLSelectElement>("combobox", { name: "Road" });
  const options = within(list).getAllByRole<HTMLOptionElement>("option");
  expect(options.map(({ text }) => text)).toEqual([
    "Choose a road by name",
    "Bishop Road",
    "High Road",
  ]);
  fireEvent.change(list, { target: { value: "1001" } });
  expect(map.props.selected).toBe(1001);
});

test("says why a road has no result", async () => {
  await renderPage();
  fireEvent.click(screen.getByText("Road on the map"));
  expect(
    await screen.findByText("No result for this road: inside a joined junction."),
  ).toBeTruthy();
});

test("says when no road has enough vehicles", async () => {
  replace("/simulation/network", (url) =>
    Response.json({ ...createState(url.searchParams.get("time")!), slowest: [] }),
  );
  await renderPage();
  expect(screen.getByText("No road has enough vehicles at this time.")).toBeTruthy();
});

test("says when the simulation holds no results", async () => {
  replace("/simulation/info", () => Response.json({ ...info, intervals: [] }));
  render(<CityTrafficPage />);
  expect(await screen.findByText("The simulation holds no results.")).toBeTruthy();
});

test("a failed time can be loaded again", async () => {
  await renderPage();
  replace("time=08%3A00", () => new Response(null, { status: 500 }));
  moveSlider(0);
  const retry = await screen.findByRole("button", { name: "Reload map of speeds" });
  fetchMock.mockImplementation(respond);
  fireEvent.click(retry);
  await waitFor(() => expect(screen.getByText("Road on the map")).toBeTruthy());
});

test("names problems, assumptions, sources and licences", async () => {
  await renderPage();
  const quality = getPanel("Quality of the simulation");
  expect(quality.getByText("12 to 31")).toBeTruthy();
  expect(quality.getByText("0 to 3")).toBeTruthy();
  expect(quality.getByText("99%")).toBeTruthy();
  expect(screen.getByText(/adjusted to a speed survey on Swaraj Round from 2004/)).toBeTruthy();
  expect(screen.getByText(/Road works, weather and events are not simulated/)).toBeTruthy();

  const assumptions = getPanel("Assumptions");
  expect(assumptions.getByText(/1 of 2 rest on a publication/)).toBeTruthy();
  expect(assumptions.getByText("two wheeler: 0.6; car: 0.27")).toBeTruthy();
  expect(assumptions.getByText("Sourced")).toBeTruthy();
  const source = assumptions.getByRole<HTMLAnchorElement>("link", { name: "Mix report" });
  expect(source.href).toBe("https://source.test/mix");
  expect(screen.getByRole("link", { name: "© OpenStreetMap contributors" })).toBeTruthy();
  expect(screen.getByRole("link", { name: /Eclipse SUMO 1\.29\.0/ })).toBeTruthy();
  expect(
    screen.getByText(/Identifier of the simulated roads and settings: abc123\./),
  ).toBeTruthy();
});

test("does not mix results from before and after a new simulation", async () => {
  await renderPage();
  replace("/network", (url) =>
    Response.json({ ...createState(url.searchParams.get("time")!), version: "def456" }),
  );
  moveSlider(3);
  expect(await screen.findByText("New results are available")).toBeTruthy();
  expect(screen.queryByText("Road on the map")).toBeNull();

  fetchMock.mockImplementation(respond);
  replace("/info", () => Response.json({ ...info, version: "def456" }));
  fireEvent.click(screen.getByRole("button", { name: "Show the new results" }));
  // The roads still belong to the earlier simulation.
  await waitFor(() => expect(screen.getByText("New results are available")).toBeTruthy());

  fetchMock.mockImplementation(async (url) =>
    Response.json({ ...(await (await respond(url)).json()), version: "def456" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Show the new results" }));
  expect(await screen.findByText("Road on the map")).toBeTruthy();
});
