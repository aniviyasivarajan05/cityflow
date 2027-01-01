import type {
  Accuracy,
  LevelAccuracy,
  LevelScores,
  ModelComparison,
  NetworkSnapshot,
  SensorForecasts,
} from "@/lib/forecasts";
import { respond as respondToOthers } from "@/test/fixtures";

const HORIZONS = [15, 30, 60, 120];
const addMinutes = (time: string, minutes: number) =>
  new Date(Date.parse(time) + minutes * 60_000).toISOString();

const time_zone = "America/Los_Angeles";
/** Monday 21:30 and Tuesday 16:30 to 17:30 local time. */
export const times = {
  time_zone,
  default_issued_at: "2017-06-14T00:00:00Z",
  horizons_minutes: HORIZONS,
  issued_at: [
    "2017-06-13T04:30:00Z",
    "2017-06-13T23:30:00Z",
    "2017-06-14T00:00:00Z",
    "2017-06-14T00:30:00Z",
  ],
};

const factor = (label: string, importance_kmh: number) => ({
  feature: label,
  label,
  importance_kmh,
});
export const model = {
  model_type: "XGBoost",
  model_version: "1.0.0",
  data_version: "abc",
  source: {
    name: "PEMS-BAY",
    licence: "CC BY 4.0",
    licence_url: "https://creativecommons.org/licenses/by/4.0/",
    source_url: "https://zenodo.org/records/5146275",
  },
  training_period: ["2017-01-01", "2017-05-07"],
  test_period: ["2017-05-25", "2017-06-30"],
  sensors: 317,
  interval_level: 0.8,
  congestion_ratio: 0.7,
  factors: {
    all: [factor("Usual change in speed", 1.7)],
    congested: [factor("Latest usable speed", 6.2)],
  },
  factor_method: "shap",
};

const place = { freeway: 85, direction: "S", latitude: 37.3, longitude: -121.9 };
export const createNetwork = (issued_at: string, minutes: number): NetworkSnapshot => ({
  issued_at,
  target_at: addMinutes(issued_at, minutes),
  time_zone,
  summary: {
    average_speed_kmh: 79.03,
    average_latest_kmh: 83.5,
    congested_sensors: 1,
    compared_sensors: 1,
    observed_congested_sensors: 0,
    mean_absolute_error_kmh: 5.24,
  },
  total: 2,
  sensors: [
    {
      ...place,
      sensor_id: "1",
      free_flow_kmh: 110,
      latest_kmh: 13.2,
      speed_kmh: 14.8,
      speed_ratio: 0.1345,
      observed_kmh: 11.8,
    },
    {
      ...place,
      sensor_id: "2",
      free_flow_kmh: 100,
      latest_kmh: 98,
      speed_kmh: 97,
      speed_ratio: 0.97,
      observed_kmh: null,
    },
  ],
});

export const createSensor = (sensor_id: string, issued_at: string): SensorForecasts => ({
  ...place,
  sensor_id,
  lanes: 3,
  free_flow_kmh: 110,
  issued_at,
  time_zone,
  recent: [
    { time: addMinutes(issued_at, -5), speed_kmh: 15 },
    { time: issued_at, speed_kmh: null },
  ],
  forecasts: HORIZONS.map((horizon_minutes) => ({
    horizon_minutes,
    target_at: addMinutes(issued_at, horizon_minutes),
    speed_kmh: 14.84,
    lower_kmh: 9.5,
    upper_kmh: 21.8,
    observed_kmh: horizon_minutes === 120 ? null : horizon_minutes === 60 ? 40 : 11.8,
  })),
  afterwards: [{ time: addMinutes(issued_at, 5), speed_kmh: 12 }],
});

const errors = (values: number[]) =>
  values.map((mae_kmh, index) => ({ horizon_minutes: HORIZONS[index], mae_kmh }));
const createSegment = (
  selected: number[],
  baseline: number[],
  coverage: number,
): Accuracy["all"] => ({
  models: [
    { name: "last", label: "Last value", role: "baseline", horizons: errors(baseline) },
    { name: "ridge", label: "Ridge", role: "alternative", horizons: errors([2.5, 3.1, 3.6, 3.9]) },
    { name: "xgboost", label: "XGBoost", role: "selected", horizons: errors(selected) },
  ],
  selected: HORIZONS.map((horizon_minutes) => ({
    horizon_minutes,
    baseline: "last",
    improvement_percent: 7.9,
    improvement_interval: [4.2, 11.4],
    coverage,
  })),
});
const createScores = (severe: number): LevelScores => ({
  recall: { severe, congested: 0.6, slow: 0.5, free: 0.98 },
  average_recall: (severe + 0.6 + 0.5 + 0.98) / 4,
  accuracy: 0.94,
  congestion_recall: 0.865,
  congestion_precision: 0.899,
  matrix: [
    [80, 15, 5, 0],
    [10, 60, 20, 10],
    [0, 10, 50, 40],
    [0, 10, 10, 980],
  ],
});
export const levels: LevelAccuracy = {
  levels: [
    { key: "severe", label: "Severe", from_ratio: 0 },
    { key: "congested", label: "Congested", from_ratio: 0.5 },
    { key: "slow", label: "Slow", from_ratio: 0.7 },
    { key: "free", label: "Free", from_ratio: 0.85 },
  ],
  horizons: [
    {
      horizon_minutes: 15,
      model: createScores(0.8),
      baseline: { label: "Last value", ...createScores(0.75) },
      average_recall_difference: [0.014, 0.024],
    },
    {
      horizon_minutes: 120,
      model: createScores(0.629),
      baseline: { label: "Same time last week", ...createScores(0.668) },
      average_recall_difference: [-0.008, 0.043],
    },
  ],
};
export const accuracy: Accuracy = {
  interval_level: 0.8,
  all: createSegment([2, 2.6, 3, 3.2], [2.6, 3.6, 5, 7.4], 0.797),
  congested: createSegment([8, 11.2, 13.7, 15.1], [9, 13.7, 20.8, 32.7], 0.712),
  sensor_errors: [
    { horizon_minutes: 60, median_kmh: 2.75, highest_kmh: 10.14, highest_sensor_id: "400971" },
  ],
};

const createFigures = (mae_kmh: number, runs: boolean, coverage: number | null) => ({
  mae_kmh,
  mae_spread_kmh: runs ? 0.014 : null,
  rmse_kmh: 2 * mae_kmh,
  rmse_spread_kmh: runs ? 0.02 : null,
  coverage,
});
const createModel = (
  name: string,
  label: string,
  family: ModelComparison["models"][number]["family"],
  error: number,
): ModelComparison["models"][number] => {
  const network = family === "neural_network";
  const coverage = network || name === "xgboost" ? 0.797 : null;
  return {
    name,
    label,
    family,
    in_use: name === "xgboost",
    training_runs: network ? 3 : 1,
    horizons: HORIZONS.map((horizon_minutes) => ({
      horizon_minutes,
      all: createFigures(error, network, coverage),
      congested: createFigures(4 * error, network, coverage && 0.7),
      average_recall: 0.692,
    })),
    size:
      family === "baseline"
        ? null
        : { megabytes: 0.07, training_minutes: 21.5, forecast_milliseconds: 12.3 },
  };
};
export const comparison: ModelComparison = {
  in_use: "XGBoost",
  reference: "XGBoost",
  chosen: "XGBoost",
  test_windows: 3_257_051,
  models: [
    createModel("last_value", "Last value", "baseline", 3.6),
    createModel("xgboost", "XGBoost", "machine_learning", 2.62),
    createModel("gru", "GRU", "neural_network", 2.8),
  ],
  differences: [
    {
      name: "gru",
      validation: { improvement_percent: -6.9, interval: [-8.2, -5.5], verdict: "worse" },
      test: { improvement_percent: 0.4, interval: [-1.1, 1.9], verdict: "not_clear" },
    },
  ],
};

export const notLoaded = () =>
  Response.json(
    {
      error: {
        code: "service_unavailable",
        message: "Forecasts have not been loaded",
        details: null,
      },
    },
    { status: 503 },
  );

/** Stands in for the CityFlow API, including its forecast endpoints. */
export async function respond(url: string): Promise<Response> {
  const { pathname, searchParams } = new URL(url);
  const path = pathname.replace("/api/v1/forecasts/", "");
  const issuedAt = searchParams.get("issued_at") ?? "";
  if (path === "times") return Response.json(times);
  if (path === "model") return Response.json(model);
  if (path === "accuracy") return Response.json(accuracy);
  if (path === "levels") return Response.json(levels);
  if (path === "comparison") return Response.json(comparison);
  if (path === "network") {
    return Response.json(createNetwork(issuedAt, Number(searchParams.get("horizon"))));
  }
  if (path.startsWith("sensors/")) {
    return Response.json(createSensor(path.replace("sensors/", ""), issuedAt));
  }
  return respondToOthers(url);
}
