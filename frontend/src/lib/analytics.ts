import { get } from "@/lib/api";
import { formatPercent } from "@/lib/format";

export type DayType = "all" | "weekday" | "weekend";

export interface Filters {
  /** ISO dates. Undefined selects the first or last day of the data. */
  startDate?: string;
  endDate?: string;
  dayType: DayType;
}

export interface Dataset {
  name: string;
  first_date: string;
  last_date: string;
  licence: string;
  licence_url: string;
  source_url: string;
  congestion_ratio: number;
  free_flow_percentile: number;
}

export interface SpeedBin {
  from_kmh: number;
  to_kmh: number;
  share: number;
}

export interface Summary {
  dataset: Dataset;
  days: number;
  sensors: number;
  analysed_readings: number;
  average_speed_kmh: number | null;
  congestion_rate: number | null;
  worst_hour: {
    hour: number;
    congestion_rate: number;
    average_speed_kmh: number;
  } | null;
  coverage: number;
  speed_distribution: SpeedBin[];
  full_period: {
    weekday_weekend: {
      speed_kmh: { difference: number; interval: [number, number] };
    } | null;
  };
}

export interface ProfileHour {
  hour: number;
  average_speed_kmh: number | null;
  congestion_rate: number | null;
}

export interface ProfileSeries {
  day_type: "weekday" | "weekend";
  hours: ProfileHour[];
}

export interface HeatmapCell extends ProfileHour {
  iso_weekday: number;
}

export interface Sensor {
  sensor_id: string;
  freeway: number;
  direction: string;
  latitude: number;
  longitude: number;
  free_flow_kmh: number | null;
  average_speed_kmh: number | null;
  speed_ratio: number | null;
  congestion_rate: number | null;
  coverage: number;
}

export interface SensorDetail {
  sensor: Sensor;
  lanes: number;
  series: ProfileSeries[];
}

const BASE = "/api/v1/analytics";

/** Also identifies the request, so equal filters give equal text. */
export function toQuery({ startDate, endDate, dayType }: Filters): string {
  const parameters = new URLSearchParams({ day_type: dayType });
  if (startDate) parameters.set("start_date", startDate);
  if (endDate) parameters.set("end_date", endDate);
  return parameters.toString();
}

export const getSummary = (query: string) =>
  get<Summary>(`${BASE}/summary?${query}`, "dataset");
export const getProfile = (query: string) =>
  get<{ series: ProfileSeries[] }>(`${BASE}/hourly-profile?${query}`, "series");
export const getHeatmap = (query: string) =>
  get<{ cells: HeatmapCell[] }>(`${BASE}/heatmap?${query}`, "cells");
/** All sensors, because the map also shows those with little data. */
export const getSensors = (query: string) =>
  get<{ sensors: Sensor[] }>(
    `${BASE}/sensors?${query}&min_coverage=0&limit=500`,
    "sensors",
  );
export const getSensor = (sensorId: string, query: string) =>
  get<SensorDetail>(`${BASE}/sensors/${sensorId}?${query}`, "sensor");

/** Sensors with less data are shown on the map as such and left out of the ranking. */
export const MIN_COVERAGE = 0.8;

const DIRECTIONS: Record<string, string> = {
  N: "north",
  S: "south",
  E: "east",
  W: "west",
};

export const getRoadName = ({
  freeway,
  direction,
}: Pick<Sensor, "freeway" | "direction">) =>
  `Freeway ${freeway} ${DIRECTIONS[direction] ?? direction}`;

export interface ScaleStep {
  /** Values from here up to the next step belong to this step. */
  from: number;
  label: string;
  color: string;
}

/** Average speed as a share of the free-flow speed, slowest first. */
export const SPEED_RATIO_STEPS: ScaleStep[] = [
  { from: 0, label: "Below 80%", color: "var(--color-scale-5)" },
  { from: 0.8, label: "80 to 85%", color: "var(--color-scale-4)" },
  { from: 0.85, label: "85 to 90%", color: "var(--color-scale-3)" },
  { from: 0.9, label: "90 to 95%", color: "var(--color-scale-2)" },
  { from: 0.95, label: "95% or more", color: "var(--color-scale-1)" },
];

/** Share of congested readings. */
export const CONGESTION_STEPS: ScaleStep[] = [
  { from: 0, label: "Below 2%", color: "var(--color-scale-0)" },
  { from: 0.02, label: "2 to 10%", color: "var(--color-scale-1)" },
  { from: 0.1, label: "10 to 20%", color: "var(--color-scale-2)" },
  { from: 0.2, label: "20 to 30%", color: "var(--color-scale-3)" },
  { from: 0.3, label: "30 to 40%", color: "var(--color-scale-4)" },
  { from: 0.4, label: "40% or more", color: "var(--color-scale-5)" },
];

export function getStep(steps: ScaleStep[], value: number): ScaleStep {
  return steps.findLast(({ from }) => value >= from) ?? steps[0];
}

export const formatRatio = (ratio: number) => `${formatPercent(ratio)} of free flow`;

function getMonth(date: string): string {
  return new Intl.DateTimeFormat("en-GB", { month: "long", timeZone: "UTC" }).format(
    new Date(date),
  );
}

/** For example "January to June 2017". */
export function formatPeriod({ first_date, last_date }: Dataset): string {
  const [firstYear, lastYear] = [first_date.slice(0, 4), last_date.slice(0, 4)];
  const start =
    firstYear === lastYear
      ? getMonth(first_date)
      : `${getMonth(first_date)} ${firstYear}`;
  return `${start} to ${getMonth(last_date)} ${lastYear}`;
}
