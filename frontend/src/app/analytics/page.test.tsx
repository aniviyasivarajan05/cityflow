import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import { TopBar } from "@/components/top-bar";
import { respond, summary } from "@/test/analytics-fixtures";
import AnalyticsPage from "./page";

vi.mock("next/navigation", () => ({ usePathname: () => "/analytics" }));
// The map needs WebGL and is covered by its own test.
vi.mock("@/components/analytics/sensor-map", () => ({
  SensorMap: ({ onSelect }: { onSelect: (sensorId: string) => void }) => (
    <button onClick={() => onSelect("3")}>Sensor 3 on the map</button>
  ),
}));

const fetchMock = vi.fn(respond);

function renderPage() {
  render(
    <CityProvider>
      <TopBar />
      <AnalyticsPage />
    </CityProvider>,
  );
}

const getRequests = (path: string) =>
  fetchMock.mock.calls.map(([url]) => url).filter((url) => url.includes(path));
const getSensorOrder = () =>
  within(screen.getByRole("table", { name: "Most congested sensors" }))
    .getAllByRole("rowheader")
    .map((cell) => cell.textContent);

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("names the region and period of the data, and not the city", async () => {
  renderPage();

  expect(await screen.findByText("Historical data, January to June 2017")).toBeTruthy();
  expect(screen.getByText("San Francisco Bay Area")).toBeTruthy();
  expect(
    await screen.findByRole("button", { name: /System status:\s*Operational/ }),
  ).toBeTruthy();
  expect(screen.queryByText("Thrissur")).toBeNull();
});

test("shows key figures and the difference with its interval", async () => {
  renderPage();

  const figures = screen.getByRole("region", { name: "Key figures" });
  expect(within(figures).getByText("Loading key figures…")).toBeTruthy();
  expect(await within(figures).findByText("100.5")).toBeTruthy();
  for (const value of ["6.9%", "17:00", "27.6% congested", "95.5%"]) {
    expect(within(figures).getByText(value)).toBeTruthy();
  }
  expect(
    screen.getByText(/weekdays are 6.5 km\/h slower.*interval 6.1 to 6.8 km\/h/),
  ).toBeTruthy();
});

test("ranks sensors with enough data and sorts them", async () => {
  renderPage();

  await screen.findByRole("table", { name: "Most congested sensors" });
  expect(getSensorOrder()).toEqual(["1", "2"]);

  fireEvent.click(screen.getByRole("button", { name: "Speed (km/h)" }));
  expect(getSensorOrder()).toEqual(["1", "2"]);
  fireEvent.click(screen.getByRole("button", { name: "Speed (km/h)" }));
  expect(getSensorOrder()).toEqual(["2", "1"]);
  expect(
    screen
      .getByRole("columnheader", { name: "Speed (km/h)" })
      .getAttribute("aria-sort"),
  ).toBe("ascending");
});

test("shows the sensor chosen in the table or on the map", async () => {
  renderPage();

  const list = await screen.findByRole<HTMLSelectElement>("combobox", {
    name: "Sensor",
  });
  expect(list.value).toBe("1");

  fireEvent.click(screen.getByRole("button", { name: "Show sensor 2" }));
  expect(list.value).toBe("2");
  await vi.waitFor(() => expect(getRequests("/sensors/2?")).toHaveLength(1));

  fireEvent.click(screen.getByRole("button", { name: "Sensor 3 on the map" }));
  expect(list.value).toBe("3");
  await vi.waitFor(() => expect(getRequests("/sensors/3?")).toHaveLength(1));
});

test("applies valid filters to every request and explains invalid dates", async () => {
  renderPage();
  await screen.findByText("Historical data, January to June 2017");

  fireEvent.click(screen.getByRole("button", { name: "Weekends" }));
  const start = screen.getByLabelText("Start date");
  fireEvent.change(start, { target: { value: "2017-03-01" } });
  const query = "day_type=weekend&start_date=2017-03-01&end_date=2017-06-30";
  await vi.waitFor(() => {
    for (const path of ["summary", "hourly-profile", "heatmap", "sensors", "sensors/1"]) {
      expect(getRequests(`${path}?${query}`)).toHaveLength(1);
    }
  });

  const requests = fetchMock.mock.calls.length;
  fireEvent.change(start, { target: { value: "2018-01-01" } });
  expect(
    screen.getByText("Choose dates from 2017-01-01 to 2017-06-30."),
  ).toBeTruthy();
  expect(start.getAttribute("aria-invalid")).toBe("true");
  expect(fetchMock.mock.calls).toHaveLength(requests);
});

test("shows details of a heatmap cell with the arrow keys", async () => {
  renderPage();

  const heatmap = await screen.findByRole("table", { name: /by weekday and hour/ });
  fireEvent.focus(heatmap);
  expect(screen.getByText("Monday, 00:00 to 01:00")).toBeTruthy();
  fireEvent.keyDown(heatmap, { key: "ArrowDown" });
  fireEvent.keyDown(heatmap, { key: "ArrowRight" });
  expect(screen.getByText("Tuesday, 01:00 to 02:00")).toBeTruthy();
});

test("says when a selection has no data", async () => {
  fetchMock.mockImplementation(async (url) =>
    url.includes("/summary")
      ? Response.json({ ...summary, analysed_readings: 0, speed_distribution: [] })
      : respond(url),
  );
  renderPage();

  expect(
    await screen.findAllByText("No data for the selected dates and days."),
  ).toHaveLength(2);
});

test("shows errors when the backend is unavailable and recovers on retry", async () => {
  fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
  renderPage();

  expect(await screen.findByText("The key figures could not be loaded.")).toBeTruthy();
  expect(screen.getByText(/^Historical data/).textContent).toBe("Historical data");

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Reload key figures" }));
  expect(await screen.findByText("100.5")).toBeTruthy();
});
