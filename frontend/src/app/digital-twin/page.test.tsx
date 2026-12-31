import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import type { TwinMap } from "@/components/twin/twin-map";
import { navigation } from "@/config/navigation";
import { createScenarioRow, createServer, respondTwin, type TwinServer } from "@/test/twin-fixtures";
import DigitalTwinPage from "./page";

type MapProps = Parameters<typeof TwinMap>[0];
const map = vi.hoisted(() => ({ props: {} as MapProps }));

// The map needs WebGL and is covered by its own test.
vi.mock("@/components/twin/twin-map", async (load) => ({
  ...(await load<object>()),
  TwinMap: (props: MapProps) => {
    map.props = props;
    return <p>Map</p>;
  },
}));

let server: TwinServer;
const fetchMock = vi.fn();

async function renderPage(values: Partial<TwinServer> = {}) {
  server = createServer(values);
  const result = render(
    <CityProvider>
      <DigitalTwinPage />
    </CityProvider>,
  );
  await screen.findByText("Map");
  // The list decides which scenario is shown.
  await waitFor(() => expect(screen.queryByText("Loading scenarios…")).toBeNull());
  return result;
}

const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
const getPanel = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);
const pick = (id: number) => act(() => map.props.onPick(id));

beforeEach(() => {
  server = createServer();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string, options?: RequestInit) =>
    respondTwin(server, url, options),
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("is part of the navigation", () => {
  expect(navigation.map(({ href }) => href)).toContain("/digital-twin");
});

test("labels everything as simulated and names the limits", async () => {
  const { container } = await renderPage();
  await screen.findByText("Key figures");
  expect(screen.getAllByText("Simulated traffic").length).toBeGreaterThan(5);
  expect(screen.getByText("Emergency vehicle access is not modelled.")).toBeTruthy();
  expect(screen.getByText(/They are not a forecast of real traffic/)).toBeTruthy();
  expect(container.textContent).not.toMatch(/\blive\b|\bcurrent|real[- ]time/i);
});

test("shows the comparison with its spread and what is not clear", async () => {
  await renderPage();
  await screen.findByText("Key figures");
  const row = (label: RegExp) =>
    getPanel("Key figures").getByRole("rowheader", { name: label }).closest("tr")!.textContent;
  expect(row(/Trips not completed/)).toContain("50 ± 2420 ± 3+370 ± 1Clear increase");
  expect(row(/Delay per trip/)).toContain("Not clear with 3 repetitions");
  const outcomes = getPanel("What happened to the trips");
  for (const label of [/Could not start/, /Could not reach/, /Still driving/]) {
    expect(outcomes.getByRole("rowheader", { name: label })).toBeTruthy();
  }
  const gained = getPanel("Roads that gained the most traffic");
  expect(gained.getByText("+300 ± 5")).toBeTruthy();
  expect(getPanel("Open roads that lost the most traffic").getByText("−120 ± 5")).toBeTruthy();
  expect(
    getPanel("Junctions with the largest increase in queues").getByText("High Road, Swaraj Round"),
  ).toBeTruthy();
  expect(screen.getByText(/cuts off 1 other road segments with 1.2 km/)).toBeTruthy();
});

test("lists clear increases of queues before the uncertain ones", async () => {
  await renderPage();
  await screen.findByText("Key figures");
  const panel = getPanel("Junctions with the largest increase in queues");
  const names = (title: string) =>
    within(panel.getByRole("rowheader", { name: title }).closest("tbody")!)
      .getAllByRole("rowheader")
      .map(({ textContent }) => textContent);
  expect(names("Clear increases")).toEqual([
    "Clear increases",
    "Masjid Road",
    "High Road, Swaraj Round",
  ]);
  expect(names("Not clear with 3 repetitions")).toEqual([
    "Not clear with 3 repetitions",
    "College Road",
  ]);
});

test("names the release of the program and the identifier of the settings", async () => {
  await renderPage();
  expect(screen.getByRole("link", { name: /Eclipse SUMO 1\.29\.0/ })).toBeTruthy();
  expect(
    screen.getByText(/Identifier of the simulated roads and settings: abc123\./),
  ).toBeTruthy();
});

test("warns that narrow roads may carry too much traffic", async () => {
  await renderPage();
  await screen.findByText("Key figures");
  const text = /Narrow roads may carry more traffic here than they could in reality/;
  expect(getPanel("Main limits").getByText(text)).toBeTruthy();
  expect(
    getPanel("Roads that gained the most traffic").getByText(/more than narrow roads could/),
  ).toBeTruthy();
});

test("switches the map between before, after and the difference", async () => {
  await renderPage();
  await screen.findByText("Key figures");
  expect(map.props.view).toBe("difference");
  expect(button("Difference").getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(button("Before"));
  expect(map.props.view).toBe("before");
  expect(screen.getByRole("list", { name: "Vehicles per hour without the closure" })).toBeTruthy();
  fireEvent.click(button("After"));
  expect(map.props.view).toBe("after");
  expect(map.props.closures).toEqual([{ segment_id: 2000, direction: "both" }]);
  fireEvent.click(button("Choose roads"));
  expect(map.props.closures).toEqual([]);
});

test("closes roads on the map and starts a simulation", async () => {
  await renderPage({ scenarios: [], created: { reused: false, warning: "The closure cuts off 1 road." } });
  expect(screen.getByText(/There are no scenarios yet/)).toBeTruthy();
  expect(button("Start simulation").disabled).toBe(true);
  expect(button("Before").disabled).toBe(true);

  pick(2000);
  fireEvent.change(screen.getByLabelText("Closed direction of High Road"), {
    target: { value: "backward" },
  });
  expect(screen.getByRole("option", { name: "Only towards the south" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Compare until"), { target: { value: "18:15" } });
  fireEvent.change(screen.getByLabelText("Closed from"), { target: { value: "17:15" } });
  expect(screen.getByText(/Expected time: about 6 minutes/)).toBeTruthy();
  fireEvent.click(button("Busy centre"));
  expect(screen.getByText(/expected time is known after the first scenario/)).toBeTruthy();
  fireEvent.click(button("Start simulation"));

  expect(await screen.findByText(/added to the queue. The closure cuts off 1 road/)).toBeTruthy();
  expect(server.requests).toEqual([
    {
      path: "/scenarios",
      body: {
        name: "High Road closed",
        closures: [{ segment_id: 2000, direction: "backward" }],
        window_start: "17:00",
        window_end: "18:15",
        closure_start: "17:15",
        closure_end: "18:15",
        level: "busy_centre",
      },
    },
  ]);
  expect(await screen.findByText("Waiting for the scenarios before it")).toBeTruthy();
});

test("closes roads by name without the map", async () => {
  await renderPage();
  fireEvent.change(screen.getByLabelText("Find a road by name"), {
    target: { value: "Swaraj Round" },
  });
  const parts = within(screen.getByRole("list", { name: "Parts of Swaraj Round" }));
  fireEvent.click(parts.getAllByRole("checkbox")[0]);
  expect(map.props.closures).toEqual([{ segment_id: 1000, direction: "both" }]);
  fireEvent.click(button("Close all parts"));
  expect(map.props.closures).toHaveLength(2);
  fireEvent.click(screen.getAllByRole("button", { name: "Open Swaraj Round again" })[0]);
  expect(map.props.closures).toEqual([{ segment_id: 1001, direction: "both" }]);
  fireEvent.click(button("Open all roads"));
  expect(map.props.closures).toEqual([]);
});

test("limits the number of closed roads", async () => {
  await renderPage({ scenarios: [] });
  for (const { id } of map.props.roads) pick(id);
  expect(map.props.closures).toHaveLength(3);
  expect(screen.getByText("3 of at most 3 road segments")).toBeTruthy();
});

test("explains why a scenario was refused", async () => {
  await renderPage();
  fireEvent.click(button("Choose roads"));
  pick(2000);
  const message = "The closure cuts off 12 other road segments";
  fetchMock.mockImplementation(async (url: string, options?: RequestInit) =>
    options?.method === "POST"
      ? Response.json({ error: { message } }, { status: 422 })
      : respondTwin(server, url, options),
  );
  fireEvent.click(button("Start simulation"));
  expect((await screen.findByRole("alert")).textContent).toBe(`Not started. ${message}.`);
});

test("follows the progress and cancels the run", async () => {
  await renderPage({
    scenarios: [
      createScenarioRow({ state: "running", progress: 0.42, step: "Simulating with the closure" }),
    ],
  });
  fireEvent.click(button("Example: High Road closed"));
  expect(screen.getByText("Simulating with the closure")).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("42");
  fireEvent.click(button("Cancel simulation"));
  expect(await screen.findByText("The simulation was cancelled")).toBeTruthy();
  expect(server.requests).toEqual([{ path: "/scenarios/id-1/cancel", body: null }]);
  fireEvent.click(button("Run it again"));
  await waitFor(() => expect(server.requests).toHaveLength(2));
});

test("loads the results when the run has finished", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  await renderPage({ scenarios: [createScenarioRow({ state: "running", progress: 0.9 })] });
  fireEvent.click(button("Example: High Road closed"));
  expect(screen.queryByText("Key figures")).toBeNull();
  server.scenarios = [createScenarioRow()];
  await act(() => vi.advanceTimersByTimeAsync(3100));
  expect(await screen.findByText("Key figures")).toBeTruthy();
});

test("shows the reason of a failure", async () => {
  await renderPage({
    scenarios: [createScenarioRow({ state: "failed", error: "The simulation took too long" })],
  });
  fireEvent.click(button("Example: High Road closed"));
  expect(screen.getByText("The simulation failed")).toBeTruthy();
  expect(screen.getByText("The simulation took too long.")).toBeTruthy();
});

test("says how to start a missing worker", async () => {
  await renderPage({ worker: { state: "stopped" } });
  expect(screen.getByText("The simulation worker is not running")).toBeTruthy();
  expect(screen.getByText(/-m simulation worker/)).toBeTruthy();
});

test("says when the queue cannot be reached", async () => {
  await renderPage({ worker: { state: "unknown" } });
  expect(screen.getByText("The simulation queue cannot be reached")).toBeTruthy();
});

test("shows an outdated result only on request and marks it", async () => {
  await renderPage({ scenarios: [createScenarioRow({ outdated: true })] });
  expect(screen.queryByText("Key figures")).toBeNull();
  expect(screen.getByRole("cell", { name: "Outdated" })).toBeTruthy();
  fireEvent.click(button("Example: High Road closed"));
  expect(await screen.findByText("Key figures")).toBeTruthy();
  expect(screen.getByText(/must not be compared with the other results/)).toBeTruthy();
});

test("does not mix results from before and after a new simulation", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  await renderPage();
  server.version = "def456";
  await act(() => vi.advanceTimersByTimeAsync(15_100));
  expect(await screen.findByText("New results are available")).toBeTruthy();
  expect(screen.queryByText("Key figures")).toBeNull();
  fireEvent.click(button("Show the new results"));
  expect(await screen.findByText("Map")).toBeTruthy();
});

test("explains a missing setup and loads again", async () => {
  fetchMock.mockImplementation(async () =>
    Response.json(
      { error: { message: "The Digital Twin has not been set up" } },
      { status: 503 },
    ),
  );
  render(
    <CityProvider>
      <DigitalTwinPage />
    </CityProvider>,
  );
  expect(screen.getByText("Loading Digital Twin…")).toBeTruthy();
  expect(await screen.findByText("The Digital Twin has not been set up.")).toBeTruthy();
  expect(screen.getByText("Simulated traffic")).toBeTruthy();
  fetchMock.mockImplementation(async (url: string, options?: RequestInit) =>
    respondTwin(server, url, options),
  );
  fireEvent.click(button("Reload Digital Twin"));
  expect(await screen.findByText("Map")).toBeTruthy();
});
