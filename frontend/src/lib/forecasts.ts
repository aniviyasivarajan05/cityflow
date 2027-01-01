import type { Dataset } from "@/lib/analytics";
import { get } from "@/lib/api";
import type { LevelKey } from "@/lib/congestion";

export interface Factor {
  feature: string;
  label: string;
  importance_kmh: number;
}

export interface ModelInformation {
  model_type: string;
  model_version: string;
  data_version: string;
  source: Pick<Dataset, "name" | "licence" | "licence_url" | "source_url">;
  /** First and last local date. */
  training_period: [string, string];
  test_period: [string, string];
  sensors: number;
  interval_level: number;
  congestion_ratio: number;
  factors: { all: Factor[]; congested: Factor[] };
  factor_method: "shap" | "exchange";
}

export interface AvailableTimes {
  time_zone: string;
  default_issued_at: string;
  horizons_minutes: number[];
  issued_at: string[];
}

export interface SensorForecast {
  sensor_id: string;
  freeway: number;
  direction: string;
  latitude: number;
  longitude: number;
  free_flow_kmh: number;
  latest_kmh: number | null;
  speed_kmh: number;
  speed_ratio: number;
  observed_kmh: number | null;
}

export interface NetworkSnapshot {
  issued_at: string;
  target_at: string;
  time_zone: string;
  summary: {
    average_speed_kmh: number;
    average_latest_kmh: number | null;
    congested_sensors: number;
    compared_sensors: number;
    observed_congested_sensors: number;
    mean_absolute_error_kmh: number | null;
  };
  total: number;
  /** Slowest compared with free flow first. */
  sensors: SensorForecast[];
}

export interface Reading {
  time: string;
  speed_kmh: number | null;
}

export interface HorizonForecast {
  horizon_minutes: number;
  target_at: string;
  speed_kmh: number;
  lower_kmh: number;
  upper_kmh: number;
  observed_kmh: number | null;
}

export interface SensorForecasts {
  sensor_id: string;
  freeway: number;
  direction: string;
  lanes: number;
  free_flow_kmh: number | null;
  issued_at: string;
  time_zone: string;
  recent: Reading[];
  forecasts: HorizonForecast[];
  afterwards: Reading[];
}

export interface ModelAccuracy {
  name: string;
  label: string;
  role: "selected" | "baseline" | "alternative";
  horizons: { horizon_minutes: number; mae_kmh: number }[];
}

export interface SegmentAccuracy {
  models: ModelAccuracy[];
  /** The selected model compared with the best baseline. */
  selected: {
    horizon_minutes: number;
    baseline: string;
    improvement_percent: number;
    improvement_interval: [number, number];
    coverage: number;
  }[];
}

export interface Accuracy {
  interval_level: number;
  all: SegmentAccuracy;
  congested: SegmentAccuracy;
  sensor_errors: {
    horizon_minutes: number;
    median_kmh: number;
    highest_kmh: number;
    highest_sensor_id: string;
  }[];
}

export interface LevelScores {
  recall: Record<LevelKey, number | null>;
  average_recall: number;
  accuracy: number;
  /** Congested and severe together. */
  congestion_recall: number | null;
  congestion_precision: number | null;
  /** Forecasts by observed level (row) and forecast level (column). */
  matrix: number[][];
}

export interface LevelAccuracy {
  levels: { key: LevelKey; label: string; from_ratio: number }[];
  horizons: {
    horizon_minutes: number;
    model: LevelScores;
    baseline: LevelScores & { label: string };
    average_recall_difference: [number, number];
  }[];
}

interface ErrorFigures {
  mae_kmh: number;
  /** Standard deviation over the training runs, or null for a single run. */
  mae_spread_kmh: number | null;
  rmse_kmh: number;
  rmse_spread_kmh: number | null;
  coverage: number | null;
}

export interface ComparedHorizon {
  horizon_minutes: number;
  all: ErrorFigures;
  congested: ErrorFigures;
  average_recall: number;
}

export interface ComparedModel {
  name: string;
  label: string;
  family: "baseline" | "machine_learning" | "neural_network";
  /** Whether the stored forecasts come from this model. */
  in_use: boolean;
  training_runs: number;
  horizons: ComparedHorizon[];
  size: {
    megabytes: number;
    training_minutes: number;
    forecast_milliseconds: number;
  } | null;
}

export interface ErrorDifference {
  /** Negative if the error is higher than that of the reference. */
  improvement_percent: number;
  interval: [number, number];
  verdict: "better" | "worse" | "not_clear";
}

export interface ModelComparison {
  in_use: string;
  reference: string;
  /** A network is chosen only if it is clearly better on the validation period. */
  chosen: string;
  test_windows: number;
  models: ComparedModel[];
  differences: { name: string; validation: ErrorDifference; test: ErrorDifference }[];
}

const BASE = "/api/v1/forecasts";

// These take a query like the other loaders, although they have no parameters.
export const getModel = () => get<ModelInformation>(`${BASE}/model`, "model_type");
export const getTimes = () => get<AvailableTimes>(`${BASE}/times`, "issued_at");
export const getAccuracy = () => get<Accuracy>(`${BASE}/accuracy`, "all");
export const getLevelAccuracy = () =>
  get<LevelAccuracy>(`${BASE}/levels`, "horizons");
export const getComparison = () =>
  get<ModelComparison>(`${BASE}/comparison`, "models");
export const getNetwork = (query: string) =>
  get<NetworkSnapshot>(`${BASE}/network?${query}`, "sensors");
export const getSensorForecasts = (sensorId: string, query: string) =>
  get<SensorForecasts>(`${BASE}/sensors/${sensorId}?${query}`, "forecasts");

export interface LocalTime {
  /** The instant in UTC, as given by the API. */
  time: string;
  /** Local date such as "2017-06-13". */
  date: string;
  /** Local time such as "17:00". */
  clock: string;
}

export function toLocalTimes(times: string[], timeZone: string): LocalTime[] {
  // This locale writes "2017-06-13 17:00". One formatter serves all times.
  const formatter = new Intl.DateTimeFormat("sv-SE", {
    timeZone,
    dateStyle: "short",
    timeStyle: "short",
  });
  return times.map((time) => {
    const [date, clock] = formatter.format(new Date(time)).split(" ");
    return { time, date, clock };
  });
}

/** The same clock time on another day, or the nearest one available there. */
export function findOnDate(
  times: LocalTime[],
  date: string,
  clock: string,
): LocalTime | undefined {
  const toMinutes = (value: string) => {
    const [hours, minutes] = value.split(":").map(Number);
    return hours * 60 + minutes;
  };
  const distance = (entry: LocalTime) =>
    Math.abs(toMinutes(entry.clock) - toMinutes(clock));
  return times
    .filter((entry) => entry.date === date)
    .toSorted((a, b) => distance(a) - distance(b))[0];
}

export const formatHorizon = (minutes: number) => `${minutes} min`;
