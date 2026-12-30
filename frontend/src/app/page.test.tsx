import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import OverviewPage from "./page";

const city = {
  name: "Thrissur",
  state: "Kerala",
  country: "India",
  latitude: 10.5276,
  longitude: 76.2144,
};

async function respond(url: string): Promise<Response> {
  return Response.json(url.endsWith("/city") ? city : { status: "ok" });
}

const fetchMock = vi.fn(respond);

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the description, city and API status", async () => {
  fetchMock.mockImplementation(respond);
  render(<OverviewPage />);

  expect(screen.getByRole("heading", { name: "Overview" })).toBeTruthy();
  expect(screen.getByText(/urban mobility platform/)).toBeTruthy();
  expect(screen.getByText("Checking the API…")).toBeTruthy();
  expect(await screen.findByText("Operational")).toBeTruthy();
  expect(await screen.findByText("Thrissur")).toBeTruthy();
  expect(screen.getByText("Kerala, India")).toBeTruthy();
});

test("shows errors when the backend is unavailable and recovers on retry", async () => {
  fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
  render(<OverviewPage />);

  expect(await screen.findByText("Unavailable")).toBeTruthy();
  expect(await screen.findByText("City not loaded")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Overview" })).toBeTruthy();
  expect(screen.queryByText("Operational")).toBeNull();

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Check again" }));

  expect(await screen.findByText("Operational")).toBeTruthy();
});
