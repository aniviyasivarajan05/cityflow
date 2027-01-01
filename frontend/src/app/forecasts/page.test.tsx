import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CityProvider } from "@/components/city-provider";
import { TopBar } from "@/components/top-bar";
import {
  comparison,
  createNetwork,
  createSensor,
  model,
  notLoaded,
  respond,
} from "@/test/forecast-fixtures";
import ForecastsPage from "./page";

vi.mock("next/navigation", () => ({ usePathname: () => "/forecasts" }));
// The map needs WebGL and is covered by its own test.
vi.mock("@/components/analytics/sensor-map", () => ({
  SensorMap: ({ onSelect }: { onSelect: (sensorId: string) => void }) => (
    <button onClick={() => onSelect("2")}>Sensor 2 on the map</button>
  ),
}));

const fetchMock = vi.fn(respond);

function renderPage() {
  render(
    <CityProvider>
      <TopBar />
      <ForecastsPage />
    </CityProvider>,
  );
}

const getRequests = (path: string) =>
  fetchMock.mock.calls
    .map(([url]) => decodeURIComponent(url))
    .filter((url) => url.includes(path));
/** The controls of the replay come first. The results by level have their own horizons. */
const getButton = (name: string) =>
  screen.getAllByRole<HTMLButtonElement>("button", { name })[0];
/** Answers one kind of request differently. */
const replace = (path: string, create: (url: URL) => Response) =>
  fetchMock.mockImplementation(async (url) =>
    url.includes(path) ? create(new URL(url)) : respond(url),
  );

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockImplementation(respond);
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("presents the page as a replay for the Bay Area", async () => {
  renderPage();

  expect(screen.getByText("Loading forecasts…")).toBeTruthy();
  expect(await screen.findByText("Forecast for 17:30, made at 17:00")).toBeTruthy();
  expect(screen.getByText(/^Tuesday 13 June 2017, local time in California/)).toBeTruthy();
  expect(screen.getByText("Historical replay")).toBeTruthy();
  expect(screen.getByText("San Francisco Bay Area")).toBeTruthy();
  expect(screen.getByText(/uses only data available at the selected time/)).toBeTruthy();
  expect(screen.queryByText("Thrissur")).toBeNull();
  expect(await screen.findByText(/not validated for any other place/)).toBeTruthy();
});

test("moves through the stored times and stops at both ends", async () => {
  renderPage();
  await screen.findByText("Forecast for 17:30, made at 17:00");

  fireEvent.click(getButton("Next time"));
  expect(screen.getByText("Forecast for 18:00, made at 17:30")).toBeTruthy();
  expect(getButton("Next time").disabled).toBe(true);
  for (let step = 0; step < 3; step += 1) fireEvent.click(getButton("Previous time"));
  expect(screen.getByText(/^Monday 12 June 2017/)).toBeTruthy();
  expect(getButton("Previous time").disabled).toBe(true);
  await vi.waitFor(() =>
    expect(getRequests("network?issued_at=2017-06-13T04:30:00Z&horizon=30")).toHaveLength(1),
  );
});

test("keeps the nearest clock time on another day and explains unusable dates", async () => {
  renderPage();
  await screen.findByText("Forecast for 17:30, made at 17:00");
  const date = screen.getByLabelText<HTMLInputElement>("Date");

  fireEvent.change(date, { target: { value: "2017-06-12" } });
  expect(screen.getByText("Forecast for 22:00, made at 21:30")).toBeTruthy();

  fireEvent.change(date, { target: { value: "2018-01-01" } });
  expect(screen.getByText("Choose a date from 2017-06-12 to 2017-06-13.")).toBeTruthy();
  expect(date.getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByText("Forecast for 22:00, made at 21:30")).toBeTruthy();
});

test("changes the horizon of the forecast", async () => {
  renderPage();
  await screen.findByText("Forecast for 17:30, made at 17:00");

  fireEvent.click(getButton("120 min"));
  expect(screen.getByText("Forecast for 19:00, made at 17:00")).toBeTruthy();
  expect(getButton("120 min").getAttribute("aria-pressed")).toBe("true");
  expect(await screen.findByRole("columnheader", { name: "Observed 19:00" })).toBeTruthy();
});

test("ranks slowdowns and leaves missing outcomes empty", async () => {
  renderPage();

  const table = await screen.findByRole("table", { name: /Largest expected slowdowns/ });
  const [first, second] = within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell").map((cell) => cell.textContent));
  expect(first?.slice(1)).toEqual(["13.2", "14.8", "13.5%Severe", "11.8"]);
  expect(second?.at(-1)).toBe("None");
});

test("shows every horizon of the sensor chosen in the table or on the map", async () => {
  renderPage();
  const list = await screen.findByRole<HTMLSelectElement>("combobox", { name: "Sensor" });
  await vi.waitFor(() => expect(list.value).toBe("1"));

  fireEvent.click(await screen.findByRole("button", { name: "Sensor 2 on the map" }));
  expect(list.value).toBe("2");
  await vi.waitFor(() => expect(getRequests("/sensors/2?")).toHaveLength(1));

  const table = await screen.findByRole("table", { name: /Forecast at each horizon/ });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent)).toEqual([
    "15 min14.89.5 to 21.811.8",
    "30 min14.89.5 to 21.811.8",
    "60 min14.89.5 to 21.840.0 outside",
    "120 min14.89.5 to 21.8No usable reading",
  ]);
  // The reading at the time of the forecast is missing, so an older one is named.
  expect(screen.getByText("Observed at 16:55")).toBeTruthy();
});

test("explains a sensor without a forecast", async () => {
  replace("/sensors/", ({ searchParams }) =>
    Response.json({
      ...createSensor("1", searchParams.get("issued_at") ?? ""),
      forecasts: [],
      free_flow_kmh: null,
    }),
  );
  renderPage();

  expect(await screen.findByText(/There is no forecast for this sensor/)).toBeTruthy();
});

test("compares the model with the baselines and states its weaknesses", async () => {
  renderPage();

  const congested = await screen.findByRole("table", { name: /^Congested periods/ });
  expect(within(congested).getByRole("row", { name: /^XGBoost \(selected\)/ }).textContent).toBe(
    "XGBoost (selected)8.011.213.715.1",
  );
  expect(within(congested).getByRole("row", { name: /^Last value/ })).toBeTruthy();
  expect(screen.getByText(/errors are 4 to 4.7 times as large/)).toBeTruthy();
  expect(screen.getByText(/only 7.9% better than the baseline “Last value”/)).toBeTruthy();
  expect(screen.getByText(/10.1 km\/h at sensor 400971/)).toBeTruthy();
  expect(screen.queryByText(/practically as accurate/)).toBeNull();
});

test("describes the main factors without calling them causes", async () => {
  renderPage();

  expect(await screen.findByText("Usual change in speed")).toBeTruthy();
  expect(screen.getByText(/do not show what causes congestion/)).toBeTruthy();
  fireEvent.click(getButton("Congested periods"));
  expect(screen.getByText("Latest usable speed")).toBeTruthy();
  expect(screen.getByText("6.2 km/h")).toBeTruthy();
});

test("says when a time has no forecasts", async () => {
  replace("/network", ({ searchParams }) =>
    Response.json({
      ...createNetwork(searchParams.get("issued_at") ?? "", 30),
      total: 0,
      sensors: [],
    }),
  );
  renderPage();

  expect(await screen.findAllByText("No forecasts are stored for this time.")).toHaveLength(3);
  expect(screen.getByText("No sensor selected.")).toBeTruthy();
});

test("says when the forecasts have not been loaded and recovers on retry", async () => {
  fetchMock.mockImplementation(async (url) =>
    url.includes("/forecasts/") ? notLoaded() : respond(url),
  );
  renderPage();

  expect(await screen.findByText("Forecasts have not been loaded.")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();

  fetchMock.mockImplementation(respond);
  fireEvent.click(getButton("Reload forecasts"));
  expect(await screen.findByText("Forecast for 17:30, made at 17:00")).toBeTruthy();
});

test("reports a failed part and keeps the others", async () => {
  replace("/network", () => new Response(null, { status: 500 }));
  renderPage();

  expect(await screen.findByText("The forecast summary could not be loaded.")).toBeTruthy();
  expect(await screen.findByRole("table", { name: /^All conditions/ })).toBeTruthy();
});

test("shows how well each congestion level is forecast", async () => {
  renderPage();
  const recall = await screen.findByRole("table", {
    name: "Share of each observed level that was forecast",
  });
  const getCells = (table: HTMLElement, name: string) =>
    within(within(table).getByRole("rowheader", { name }).closest("tr")!)
      .getAllByRole("cell")
      .map(({ textContent }) => textContent);
  expect(getCells(recall, "Model")).toEqual(["80.0%", "60.0%", "50.0%", "98.0%", "72.0%"]);
  expect(getCells(recall, "Last value (baseline)")[0]).toBe("75.0%");
  const matrix = screen.getByRole("table", { name: /^Observed against forecast levels/ });
  // Shares of each observed level, then its number of readings
  expect(getCells(matrix, "Free")).toEqual(["0.0%", "1.0%", "1.0%", "98.0%", "1,000"]);
  expect(screen.getByText(/1\.4 to 2\.4 percentage points above/)).toBeTruthy();
  expect(screen.queryByText(/not clear/)).toBeNull();

  const choice = within(screen.getByRole("group", { name: "Horizon of the results" }));
  fireEvent.click(choice.getByRole("button", { name: "120 min" }));
  expect(screen.getByText(/This difference is not clear/)).toBeTruthy();
  expect(screen.getByText(/finds fewer severe readings than the baseline/)).toBeTruthy();
});

test("missing results by level do not hide the forecasts", async () => {
  replace("/levels", notLoaded);
  renderPage();
  expect(
    await screen.findByText("The results by congestion level could not be loaded."),
  ).toBeTruthy();
  expect(await screen.findByText("Sensor 2 on the map")).toBeTruthy();
});

const getModelCells = (name: RegExp) =>
  within(screen.getByRole("table", { name: "All models on the test period" }))
    .getByRole("rowheader", { name })
    .closest("tr")!.textContent;

test("compares all models and says which one makes the forecasts", async () => {
  renderPage();

  expect(
    await screen.findByText("All forecasts shown on this page come from the XGBoost model."),
  ).toBeTruthy();
  expect(screen.getByText(/No neural network was clearly better than XGBoost/)).toBeTruthy();
  expect(screen.getByText("Historical replay")).toBeTruthy();
  expect(getModelCells(/^XGBoost/)).toContain("In use2.62");
  expect(getModelCells(/^GRU/)).toContain("2.80± 0.014");
  expect(getModelCells(/^Last value/)).not.toContain("±");
  expect(screen.getByText(/same 3,257,051 windows/)).toBeTruthy();

  const networks = screen.getByRole("table", { name: /^Error of the neural networks/ });
  const cells = within(networks).getAllByRole("cell").map(({ textContent }) => textContent);
  expect(cells).toEqual([
    "6.9% higher5.5 to 8.2%Clearly higher error",
    "0.4% lower−1.9 to 1.1%Not clear",
  ]);
  const sizes = screen.getByRole("table", { name: "Size and speed" });
  expect(within(sizes).queryByRole("rowheader", { name: "Last value" })).toBeNull();
});

test("switches the measure and the conditions of the comparison", async () => {
  renderPage();
  await screen.findByText("All forecasts shown on this page come from the XGBoost model.");
  const conditions = within(screen.getByRole("group", { name: "Conditions of the comparison" }));
  const measures = within(screen.getByRole("group", { name: "Measure" }));

  fireEvent.click(conditions.getByRole("button", { name: "Congested" }));
  expect(getModelCells(/^GRU/)).toContain("11.20");
  fireEvent.click(measures.getByRole("button", { name: "Interval" }));
  expect(getModelCells(/^GRU/)).toContain("70.0%");
  const table = screen.getByRole("table", { name: "All models on the test period" });
  expect(within(table).queryByRole("rowheader", { name: "Last value" })).toBeNull();
  fireEvent.click(measures.getByRole("button", { name: "Levels" }));
  expect(getModelCells(/^Last value/)).toContain("69.2%");
  expect(
    conditions.getByRole<HTMLButtonElement>("button", { name: "Congested" }).disabled,
  ).toBe(true);
});

test("a missing comparison does not hide the forecasts", async () => {
  replace("/comparison", notLoaded);
  renderPage();
  expect(
    await screen.findByText("The comparison of all models could not be loaded."),
  ).toBeTruthy();
  expect(await screen.findByText("Sensor 2 on the map")).toBeTruthy();
});

test("explains when a neural network has replaced the earlier model", async () => {
  const models = comparison.models.map((model) => ({
    ...model,
    in_use: model.name === "gru",
  }));
  replace("/comparison", () =>
    Response.json({ ...comparison, models, in_use: "GRU", chosen: "GRU" }),
  );
  renderPage();

  expect(
    await screen.findByText("All forecasts shown on this page come from the GRU model."),
  ).toBeTruthy();
  expect(screen.getByText(/clearly lower than that of XGBoost, so it replaced XGBoost/)).toBeTruthy();
  expect(getModelCells(/^GRU/)).toContain("In use");
  expect(screen.getByText(/5\.60 instead of 5\.24 km\/h on average over the horizons/)).toBeTruthy();
  expect(getModelCells(/^XGBoost/)).not.toContain("In use");
});

test("describes how the main factors of a neural network were measured", async () => {
  replace("/model", () => Response.json({ ...model, factor_method: "exchange" }));
  renderPage();

  expect(await screen.findByText(/exchanged with that of another sensor or time/)).toBeTruthy();
  expect(screen.queryByText(/SHAP/)).toBeNull();
});
