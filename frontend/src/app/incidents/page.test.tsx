import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { AlertMap } from "@/components/incidents/alert-map";
import { navigation } from "@/config/navigation";
import { alertsInfo, createApi, json, refuse } from "@/test/alert-fixtures";
import IncidentsPage from "./page";

type MapProps = Parameters<typeof AlertMap>[0];
const map = vi.hoisted(() => ({ props: {} as MapProps }));

// The map needs WebGL and is covered by its own test.
vi.mock("@/components/incidents/alert-map", async (load) => ({
  ...(await load<object>()),
  AlertMap: (props: MapProps) => {
    map.props = props;
    return <button onClick={() => props.onSelect("alert-2")}>Sensor on the map</button>;
  },
}));

const fetchMock = vi.fn(createApi());
const getUrls = () => fetchMock.mock.calls.map(([url]) => url);
const getPosts = () => fetchMock.mock.calls.filter(([, options]) => options?.method === "POST");
const getPanel = (title: string) =>
  within(screen.getByRole("heading", { name: title }).closest("section")!);
const getList = () => within(screen.getByRole("list", { name: "Alerts" }));
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const choose = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

async function renderPage() {
  const result = render(<IncidentsPage />);
  await screen.findByText("Actual against normal speed");
  return result;
}

/** Shows alerts on the simulated days. */
async function showSimulated() {
  fireEvent.click(button("Simulated traffic"));
  await screen.findByText("All 2 places");
}

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(createApi());
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("is part of the navigation", () => {
  expect(navigation).toContainEqual(
    expect.objectContaining({ label: "Incident Center", href: "/incidents" }),
  );
});

test("labels both sources and never presents them as the present traffic", async () => {
  const { container } = await renderPage();
  const forbidden = /\blive\b|\bcurrent|real[- ]time|accident/i;
  // Beside the title, in three panels and on the button
  expect(screen.getAllByText("Historical replay, 2017")).toHaveLength(5);
  expect(container.textContent).not.toMatch(forbidden);

  await showSimulated();
  expect(screen.getAllByText("Simulated traffic")).toHaveLength(5);
  expect(screen.getAllByText("Historical replay, 2017")).toHaveLength(1);
  expect(screen.getByText(/Nothing was measured\. The cause/)).toBeTruthy();
  expect(container.textContent).not.toMatch(forbidden);
});

test("the label is visible while loading and after a failure", async () => {
  fetchMock.mockImplementation(async () => refuse("Alerts have not been loaded", 503));
  render(<IncidentsPage />);
  expect(screen.getByText("Loading alerts…")).toBeTruthy();
  expect(await screen.findByText("Alerts have not been loaded.")).toBeTruthy();
  expect(screen.getAllByText("Historical replay, 2017")).toHaveLength(2);

  fetchMock.mockImplementation(createApi());
  fireEvent.click(button("Reload alerts"));
  expect(await screen.findByText("Actual against normal speed")).toBeTruthy();
});

test("lists alerts in pages and explains the first one", async () => {
  await renderPage();
  expect(getList().getAllByRole("listitem")).toHaveLength(10);
  expect(screen.getByText("1 to 10 of 12")).toBeTruthy();
  const panel = getPanel("Selected alert");
  expect(panel.getByText("The speed fell from about 99 to 38 km/h within 30 minutes.")).toBeTruthy();
  // Local date and time in California
  expect(panel.getByText("Thursday 1 June 2017")).toBeTruthy();
  expect(panel.getByText("17:00 to 17:45")).toBeTruthy();
  expect(panel.getByText("Severe")).toBeTruthy();
  expect(panel.getByText("The cause is unknown.")).toBeTruthy();
  expect(getList().getAllByRole("button")[0].getAttribute("aria-pressed")).toBe("true");

  expect(button("Previous").hasAttribute("disabled")).toBe(true);
  fireEvent.click(button("Next"));
  expect(await screen.findByText("11 to 12 of 12")).toBeTruthy();
  expect(button("Next").hasAttribute("disabled")).toBe(true);
});

test("shows severity and status in words", async () => {
  await renderPage();
  const [first, second] = getList().getAllByRole("button");
  expect(first.textContent).toContain("Medium");
  expect(first.textContent).toContain("New");
  expect(second.textContent).toContain("Stuck sensorLow");
});

test("filters apply to the list and the map and can be reset", async () => {
  await renderPage();
  choose("Kind", "stuck_sensor");
  await waitFor(() => expect(getList().getAllByRole("listitem")).toHaveLength(1));
  await waitFor(() => expect(map.props.points).toHaveLength(1));
  await screen.findByText("The sensor kept reporting exactly 105.7 km/h.");
  // A faulty sensor says nothing about traffic.
  expect(getPanel("Selected alert").queryByText("Worst level")).toBeNull();

  choose("Severity", "high");
  expect(await screen.findByText("No alert matches the filters.")).toBeTruthy();
  expect(await screen.findByText("No alert selected.")).toBeTruthy();

  fireEvent.click(button("Reset filters"));
  expect(await screen.findByText("1 to 10 of 12")).toBeTruthy();
});

test("dates outside the data are explained and not sent", async () => {
  await renderPage();
  const requests = fetchMock.mock.calls.length;
  choose("First date", "2018-01-01");
  expect(screen.getByText("Choose dates from 2017-05-25 to 2017-06-30.")).toBeTruthy();
  expect(screen.getByLabelText("First date").getAttribute("aria-invalid")).toBe("true");
  expect(fetchMock.mock.calls).toHaveLength(requests);

  choose("First date", "2017-06-01");
  await waitFor(() =>
    expect(getUrls().some((url) => url.includes("start_date=2017-06-01"))).toBe(true),
  );
});

test("selecting on the map or in the list opens the alert", async () => {
  await renderPage();
  fireEvent.click(button("Sensor on the map"));
  expect(await screen.findByText("The sensor kept reporting exactly 105.7 km/h.")).toBeTruthy();
  expect(getList().getAllByRole("button")[1].getAttribute("aria-pressed")).toBe("true");
  await waitFor(() => expect(map.props.details?.id).toBe("alert-2"));
  fireEvent.click(getList().getAllByRole("button")[2]);
  await waitFor(() => expect(map.props.details?.id).toBe("alert-3"));
});

test("simulated alerts have a day number, times and roads", async () => {
  await renderPage();
  await showSimulated();
  const panel = getPanel("Selected alert");
  expect(panel.getByText("Simulated day 201")).toBeTruthy();
  expect(panel.getByText("All 2 places")).toBeTruthy();
  expect(screen.queryByLabelText("First date")).toBeNull();
  choose("Day", "202");
  await waitFor(() =>
    expect(getUrls().some((url) => url.includes("simulated_day=202"))).toBe(true),
  );
});

test("a status change sends the note and shows the history", async () => {
  await renderPage();
  expect(screen.getByText("The status has not been changed yet.")).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/^Note for the next change/), {
    target: { value: " Seen on the map " },
  });
  fireEvent.click(button("Confirm"));
  const result = await screen.findByText("The status is now confirmed.");
  expect(document.activeElement).toBe(result);
  expect(JSON.parse(String(getPosts()[0][1]?.body))).toEqual({
    status: "confirmed",
    expected_status: "new",
    note: "Seen on the map",
  });
  const history = within(await screen.findByRole("list", { name: "History of the status" }));
  expect(history.getByText(/New to confirmed/)).toBeTruthy();
  expect(history.getByText("“Seen on the map”")).toBeTruthy();
  expect(screen.getByText(/does not show who made a change/)).toBeTruthy();
  await waitFor(() =>
    expect(getList().getAllByRole("button")[0].textContent).toContain("Confirmed"),
  );
  expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  expect(button("Set back to new")).toBeTruthy();
});

test("a refused change shows the reason and the present state", async () => {
  await renderPage();
  const answer = createApi();
  fetchMock.mockImplementation(async (url, options) =>
    options?.method === "POST"
      ? refuse("The status was changed to closed in the meantime. Check the alert again", 409)
      : answer(url, options),
  );
  const before = getUrls().filter((url) => url.endsWith("/alert-1")).length;
  fireEvent.click(button("Dismiss"));
  expect((await screen.findByRole("alert")).textContent).toContain("in the meantime");
  await waitFor(() =>
    expect(getUrls().filter((url) => url.endsWith("/alert-1")).length).toBe(before + 1),
  );
});

test("a failed part does not hide the others", async () => {
  const answer = createApi();
  fetchMock.mockImplementation(async (url, options) =>
    url.includes("/points") ? new Response("", { status: 500 }) : answer(url, options),
  );
  await renderPage();
  expect(screen.getByText("The map of alerts could not be loaded.")).toBeTruthy();
  expect(getList().getAllByRole("listitem")).toHaveLength(10);
});

test("a source without alerts says so", async () => {
  const answer = createApi();
  fetchMock.mockImplementation(async (url, options) =>
    url.endsWith("/info") ? json({ sources: alertsInfo.sources.slice(0, 1) }) : answer(url, options),
  );
  await renderPage();
  fireEvent.click(button("Simulated traffic"));
  expect(screen.getByText("No alerts are stored for this source.")).toBeTruthy();
});

test("states what the tests of the detection show and what is unknown", async () => {
  await renderPage();
  const panel = getPanel("How reliable the alerts are");
  expect(panel.getByText(/It found 40% of the small, 73% of the medium and 86%/)).toBeTruthy();
  expect(panel.getByText(/the share of correct alerts is unknown/)).toBeTruthy();
  await showSimulated();
  expect(
    getPanel("How reliable the alerts are").getByText(/found 9 and missed 6\. 4 other/),
  ).toBeTruthy();
});

test("credits the sources and marks assumed limits of the levels", async () => {
  await renderPage();
  expect(screen.getByRole<HTMLAnchorElement>("link", { name: /PEMS-BAY/ }).href).toBe(
    "https://source.test/",
  );
  expect(screen.getByText(/The limits of 85% and 50% are assumptions/)).toBeTruthy();
  await showSimulated();
  expect(screen.getByRole("link", { name: /OpenStreetMap contributors/ })).toBeTruthy();
});
