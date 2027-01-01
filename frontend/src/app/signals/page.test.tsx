import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { SignalMap } from "@/components/signals/signal-map";
import { navigation } from "@/config/navigation";
import {
  createComparison,
  createPlan,
  notLoaded,
  overview,
  respond,
} from "@/test/signal-fixtures";
import SignalsPage from "./page";

type MapProps = Parameters<typeof SignalMap>[0];

// The map needs WebGL and is covered by its own test.
vi.mock("@/components/signals/signal-map", async (load) => ({
  ...(await load<object>()),
  SignalMap: ({ onSelect }: MapProps) => (
    <button onClick={() => onSelect("west")}>Junction on the map</button>
  ),
}));

const fetchMock = vi.fn(respond);
const replace = (path: string, create: () => Response) =>
  fetchMock.mockImplementation(async (url) => (url.includes(path) ? create() : respond(url)));
const getPanel = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);

async function renderPage() {
  const result = render(<SignalsPage />);
  await screen.findByRole("heading", { name: "Plan comparison" });
  return result;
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

test("is part of the navigation", () => {
  expect(navigation.map(({ href }) => href)).toContain("/signals");
});

test("labels every result as simulated and names the limits", async () => {
  const { container } = await renderPage();
  for (const title of [
    "Plan comparison",
    "Phases and green times",
    "Results by approach",
    "Effect on the whole area",
  ]) {
    expect(getPanel(title).getByText("Simulated traffic")).toBeTruthy();
  }
  const notice = within(screen.getByRole("region", { name: "Limits of use" }));
  expect(notice.getByText(/must not be used to set real signals/)).toBeTruthy();
  expect(notice.getByText(/timings in Thrissur are unknown/)).toBeTruthy();
  expect(
    notice.getByText(/Emergency vehicles and coordinated signals are not modelled/),
  ).toBeTruthy();
  expect(container.textContent).not.toMatch(/\blive\b|\bcurrent|real[- ]time/i);
});

test("the label and the limits are visible while loading and after a failure", async () => {
  replace("/signals/", notLoaded);
  render(<SignalsPage />);
  expect(screen.getByText("Loading signal comparison…")).toBeTruthy();
  expect(await screen.findByText("The comparison of signals has not been loaded.")).toBeTruthy();
  expect(screen.getByText("Simulated traffic")).toBeTruthy();
  expect(screen.getByText(/must not be used to set real signals/)).toBeTruthy();

  fetchMock.mockImplementation(respond);
  fireEvent.click(screen.getByRole("button", { name: "Reload signal comparison" }));
  expect(await screen.findByRole("heading", { name: "Plan comparison" })).toBeTruthy();
});

test("compares the plans in words, with their spread", async () => {
  await renderPage();
  const panel = getPanel("Plan comparison");
  expect(
    panel.getByText(
      "Clearly shorter travel times than with the default plan: Fixed plan. Clearly longer travel times: Max-pressure.",
    ),
  ).toBeTruthy();
  expect(
    panel.getByText(/^Fixed plan: queues became clearly longer at 1 junction, listed/),
  ).toBeTruthy();
  expect(panel.getByText(/chance alone can shift the average travel time/)).toBeTruthy();
  const row = within(panel.getByRole("row", { name: /^Vehicle-actuated/ }));
  expect(row.getByText("+3.0 ± 1.5")).toBeTruthy();
  expect(row.getAllByText("Not clear with 5 repetitions")).toHaveLength(2);
  expect(panel.getByRole("row", { name: /^Fixed plan\s*No detectors/ })).toBeTruthy();
});

test("says when no plan is clearly better", async () => {
  replace("/comparison", () =>
    Response.json({
      ...createComparison("evening", "mapped"),
      plans: [createPlan("fixed", "not_clear")],
    }),
  );
  await renderPage();
  expect(screen.getByText("No plan is clearly better than the default plan.")).toBeTruthy();
});

test("shows the times of the phases as text", async () => {
  await renderPage();
  const panel = getPanel("Phases and green times");
  expect(panel.getByText("Shornur Road from the north")).toBeTruthy();
  expect(panel.getByText("Cycle 55 s, always the same. No detectors")).toBeTruthy();
  expect(panel.getAllByText("16.4 s, from 13 to 40 s")).toHaveLength(3);
  expect(panel.getByText(/3 seconds of amber and 2 seconds of all red/)).toBeTruthy();
});

test("a hypothetical signal is compared with the junction without a signal", async () => {
  await renderPage();
  fireEvent.click(screen.getByText("Junction on the map"));
  const panel = getPanel("Compared junctions");
  expect(panel.getByText("M.G. Road west: hypothetical signal")).toBeTruthy();
  expect(panel.getByText(/No signal is known here/)).toBeTruthy();
  await waitFor(() =>
    expect(getPanel("Results by approach").getByText(/compared with no signal/)).toBeTruthy(),
  );
  expect(getPanel("Phases and green times").queryByText("Default plan")).toBeNull();
  expect(fetchMock.mock.calls.some(([url]) => url.endsWith("scope=hypothetical"))).toBe(true);
});

test("lists the signals of the area by kind", async () => {
  await renderPage();
  const panel = getPanel("Compared junctions");
  expect(panel.getByText("1 mapped in OpenStreetMap.", { exact: false }).textContent).toContain(
    "1 guessed by the network tool and not compared: College Road. Another 78 places",
  );
});

test("changes the traffic and the plan with buttons", async () => {
  await renderPage();
  fireEvent.click(screen.getByRole("button", { name: "Quieter period" }));
  await waitFor(() =>
    expect(fetchMock.mock.calls.some(([url]) => url.includes("case=quiet"))).toBe(true),
  );
  expect(screen.getByText("Standard demand in the afternoon")).toBeTruthy();
  const plans = within(screen.getByRole("group", { name: "Plan" }));
  fireEvent.click(plans.getByRole("button", { name: "Max-pressure" }));
  expect(plans.getByRole("button", { name: "Max-pressure" }).getAttribute("aria-pressed")).toBe(
    "true",
  );
  expect(getPanel("Effect on the whole area").getByText("Clearly longer")).toBeTruthy();
});

test("lists only clear increases of queues elsewhere", async () => {
  await renderPage();
  const area = getPanel("Effect on the whole area");
  expect(area.getByText("High Road")).toBeTruthy();
  expect(area.queryByText("Unclear Road")).toBeNull();
});

test("shows results of each approach", async () => {
  await renderPage();
  const panel = getPanel("Results by approach");
  expect(panel.getByText(/Swaraj Round from the west/)).toBeTruthy();
  expect(panel.getAllByText("−8.0 ± 1.5")).toHaveLength(2);
  expect(panel.getAllByText("Clear decrease")).toHaveLength(2);
});

test("marks outdated results", async () => {
  replace("/overview", () => Response.json({ ...overview, outdated: true }));
  await renderPage();
  expect(screen.getByText("Outdated results.")).toBeTruthy();
});

test("says when there are no junctions or no results", async () => {
  replace("/overview", () => Response.json({ ...overview, junctions: [] }));
  const { unmount } = render(<SignalsPage />);
  expect(await screen.findByText("The comparison holds no junctions.")).toBeTruthy();
  unmount();
  replace("/comparison", () =>
    Response.json({ ...createComparison("evening", "mapped"), plans: [] }),
  );
  render(<SignalsPage />);
  expect(await screen.findByText("There are no results for these junctions.")).toBeTruthy();
});

test("a failed comparison can be loaded again", async () => {
  replace("/comparison", () => new Response(null, { status: 500 }));
  render(<SignalsPage />);
  const retry = await screen.findByRole("button", { name: "Reload comparison of plans" });
  fetchMock.mockImplementation(respond);
  fireEvent.click(retry);
  expect(await screen.findByRole("heading", { name: "Plan comparison" })).toBeTruthy();
});

test("does not mix results of two comparisons", async () => {
  replace("/comparison", () =>
    Response.json({ ...createComparison("evening", "mapped"), version: "other" }),
  );
  render(<SignalsPage />);
  expect(await screen.findByText("New results are available")).toBeTruthy();
});
