import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { airQuality, respond, weather } from "@/test/fixtures";
import { AirQualityForecastPanel } from "./air-quality-forecast-panel";
import { AirQualityPanel } from "./air-quality-panel";
import { CityProvider } from "./city-provider";
import { SystemStatus } from "./system-status";
import { WeatherForecastPanel } from "./weather-forecast-panel";
import { WeatherPanel } from "./weather-panel";

const fetchMock = vi.fn(respond);

/** Replaces the response for one path and leaves the others working. */
function override(path: string, body: object, status = 200) {
  fetchMock.mockImplementation(async (url) =>
    url.endsWith(path) ? Response.json(body, { status }) : respond(url),
  );
}

function renderPanel(panel: ReactNode) {
  return render(<CityProvider>{panel}</CityProvider>);
}

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("weather shows values with source and time in the city's zone", async () => {
  const { container } = renderPanel(<WeatherPanel />);

  expect(screen.getByText("Loading weather…")).toBeTruthy();
  expect(await screen.findByText("31.4")).toBeTruthy();
  const values = [...container.querySelectorAll("dd")].map((dd) => dd.textContent);
  expect(values).toEqual(["31.4 °C", "0 mm", "12.5 km/h", "17.6 km"]);
  expect(screen.getByText(/Modelled values/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open-Meteo" })).toBeTruthy();
  expect(await screen.findByText(/5 Jan, 10:15/)).toBeTruthy();
});

test("weather names a missing measurement instead of inventing a value", async () => {
  override("/weather/current", { ...weather, visibility_m: null });
  renderPanel(<WeatherPanel />);

  expect(await screen.findByText("Not available")).toBeTruthy();
});

test("weather shows an unavailable state and recovers on retry", async () => {
  override("/weather/current", { error: {} }, 503);
  renderPanel(<WeatherPanel />);

  expect(await screen.findByText("Weather unavailable")).toBeTruthy();
  expect(screen.queryByText("°C")).toBeNull();

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Reload weather" }));
  expect(await screen.findByText("31.4")).toBeTruthy();
});

test("air quality shows values and a labelled category", async () => {
  renderPanel(<AirQualityPanel />);

  expect(screen.getByText("Loading air quality…")).toBeTruthy();
  expect(await screen.findByText("64")).toBeTruthy();
  expect(screen.getByText("Moderate")).toBeTruthy();
  expect(screen.getByText("18.3")).toBeTruthy();
  expect(screen.getByText("27.9")).toBeTruthy();
});

test("air quality without an index has no category", async () => {
  override("/air-quality/current", { ...airQuality, us_aqi: null });
  renderPanel(<AirQualityPanel />);

  expect(await screen.findByText("Not available")).toBeTruthy();
  expect(screen.queryByText("Good")).toBeNull();
});

test("air quality shows an unavailable state", async () => {
  override("/air-quality/current", { error: {} }, 503);
  renderPanel(<AirQualityPanel />);

  expect(await screen.findByText("Air quality unavailable")).toBeTruthy();
});

test("weather forecast has a legend and lists 24 hours in local time", async () => {
  renderPanel(<WeatherForecastPanel />);

  const legend = within(screen.getByRole("list", { name: "Legend" }));
  expect(legend.getByText("Temperature")).toBeTruthy();
  expect(legend.getByText("Rainfall")).toBeTruthy();

  const table = await screen.findByRole("table", { hidden: true });
  const rows = [...table.querySelectorAll("tbody tr")];
  expect(rows).toHaveLength(24);
  await vi.waitFor(() => expect(rows[0].textContent).toBe("00:00200.4"));
  expect(rows[1].textContent).toBe("01:0020.1Not available");
});

test("air quality forecast lists both series", async () => {
  renderPanel(<AirQualityForecastPanel />);

  const table = await screen.findByRole("table", { hidden: true });
  expect(table.querySelector("thead")?.textContent).toBe(
    "TimePM2.5 (µg/m³)PM10 (µg/m³)",
  );
  expect(table.querySelectorAll("tbody tr")).toHaveLength(24);
  expect(screen.getByText(/interpolated to local hours/)).toBeTruthy();
});

test("forecast shows an unavailable state", async () => {
  override("/weather/hourly", { error: {} }, 503);
  renderPanel(<WeatherForecastPanel />);

  expect(await screen.findByText("Forecast unavailable")).toBeTruthy();
});

test("system status reads the report that accompanies a 503 response", async () => {
  override(
    "/health/ready",
    { services: { postgres: { status: "up" }, redis: { status: "down" } } },
    503,
  );
  render(<SystemStatus />);

  expect(
    await screen.findByRole("button", { name: /System status:\s*Degraded/ }),
  ).toBeTruthy();
  expect(screen.getByText("Connected")).toBeTruthy();
  expect(screen.getByText("Not connected")).toBeTruthy();
});

test("a failed refresh keeps the values and marks them as out of date", async () => {
  renderPanel(
    <>
      <WeatherPanel />
      <SystemStatus />
    </>,
  );
  expect(await screen.findByText("31.4")).toBeTruthy();
  expect(screen.queryByText(/Out of date/)).toBeNull();

  fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
  fireEvent(document, new Event("visibilitychange"));

  expect(await screen.findByText("Out of date, refresh failed")).toBeTruthy();
  expect(screen.getByText("31.4")).toBeTruthy();
  // The status reports the present, so it does not keep an earlier result.
  expect(
    await screen.findByRole("button", { name: /System status:\s*Unavailable/ }),
  ).toBeTruthy();

  fetchMock.mockImplementation(respond);
  fireEvent(document, new Event("visibilitychange"));
  await vi.waitFor(() =>
    expect(screen.queryByText("Out of date, refresh failed")).toBeNull(),
  );
});
