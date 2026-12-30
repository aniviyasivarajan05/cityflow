import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import { TopBar } from "@/components/top-bar";
import { respond } from "@/test/fixtures";
import OverviewPage from "./page";

// The map needs WebGL and is covered by its own test.
vi.mock("@/components/city-map", () => ({ CityMap: () => <p>Map</p> }));

const fetchMock = vi.fn(respond);

function renderPage() {
  render(
    <CityProvider>
      <TopBar />
      <OverviewPage />
    </CityProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the city, map, conditions, forecasts and system status", async () => {
  fetchMock.mockImplementation(respond);
  renderPage();

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Overview");
  expect(screen.getByText("Loading weather…")).toBeTruthy();
  expect(await screen.findByText("Thrissur")).toBeTruthy();
  expect(screen.getByText("Kerala, India")).toBeTruthy();
  expect(screen.getByText("Map")).toBeTruthy();
  expect(await screen.findByText("31.4")).toBeTruthy();
  expect(await screen.findAllByText(/Modelled forecast/)).toHaveLength(2);
  expect(
    await screen.findByRole("button", { name: /System status:\s*Operational/ }),
  ).toBeTruthy();
});

test("shows errors when the backend is unavailable and recovers on retry", async () => {
  fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
  renderPage();

  expect(
    await screen.findByRole("button", { name: /System status:\s*Unavailable/ }),
  ).toBeTruthy();
  expect(await screen.findByText("City unavailable")).toBeTruthy();
  expect(screen.getByText("Map unavailable")).toBeTruthy();
  expect(await screen.findByText("Weather unavailable")).toBeTruthy();
  expect(await screen.findAllByText("Forecast unavailable")).toHaveLength(2);

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByText("Check again"));
  fireEvent.click(screen.getByRole("button", { name: "Reload map" }));

  expect(
    await screen.findByRole("button", { name: /System status:\s*Operational/ }),
  ).toBeTruthy();
  expect(await screen.findByText("Thrissur")).toBeTruthy();
});
