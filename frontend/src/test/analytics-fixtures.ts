import { respond as respondToOthers } from "@/test/fixtures";

export const dataset = {
  name: "PEMS-BAY",
  first_date: "2017-01-01",
  last_date: "2017-06-30",
  licence: "CC BY 4.0",
  licence_url: "https://creativecommons.org/licenses/by/4.0/",
  source_url: "https://zenodo.org/records/5146275",
  congestion_ratio: 0.7,
  free_flow_percentile: 85,
};

export const summary = {
  dataset,
  days: 181,
  sensors: 319,
  analysed_readings: 1000,
  average_speed_kmh: 100.52,
  congestion_rate: 0.0687,
  worst_hour: { hour: 17, congestion_rate: 0.2758, average_speed_kmh: 86.5 },
  coverage: 0.9552,
  speed_distribution: [
    { from_kmh: 95, to_kmh: 100, share: 0.4 },
    { from_kmh: 100, to_kmh: 105, share: 0.6 },
  ],
  full_period: {
    weekday_weekend: { speed_kmh: { difference: -6.45, interval: [-6.82, -6.07] } },
  },
};

const hours = Array.from({ length: 24 }, (_, hour) => ({
  hour,
  average_speed_kmh: 80 + hour,
  congestion_rate: hour === 17 ? 0.45 : 0.01,
}));
export const series = [
  { day_type: "weekday", hours },
  { day_type: "weekend", hours },
];
export const cells = Array.from({ length: 7 }, (_, day) =>
  hours.map((hour) => ({ ...hour, iso_weekday: day + 1 })),
).flat();

const sensor = {
  freeway: 101,
  direction: "N",
  latitude: 37.3,
  longitude: -121.9,
  free_flow_kmh: 110,
};
export const sensors = [
  { sensor_id: "1", congestion_rate: 0.3, average_speed_kmh: 80, speed_ratio: 0.727, coverage: 1 },
  { sensor_id: "2", congestion_rate: 0.2, average_speed_kmh: 70, speed_ratio: 0.636, coverage: 0.9 },
  { sensor_id: "3", congestion_rate: 0.1, average_speed_kmh: 99, speed_ratio: 0.9, coverage: 0.5 },
  { sensor_id: "4", congestion_rate: null, average_speed_kmh: null, speed_ratio: null, coverage: 0 },
].map((values) => ({ ...sensor, ...values }));

/** Stands in for the CityFlow API, including its analytics endpoints. */
export async function respond(url: string): Promise<Response> {
  const path = new URL(url).pathname.replace("/api/v1/analytics/", "");
  if (path === "summary") return Response.json(summary);
  if (path === "hourly-profile") return Response.json({ series });
  if (path === "heatmap") return Response.json({ cells });
  if (path === "sensors") return Response.json({ sensors });
  if (path.startsWith("sensors/")) {
    const found = sensors.find(({ sensor_id }) => path.endsWith(`/${sensor_id}`));
    return Response.json({ sensor: found, lanes: 4, series });
  }
  return respondToOthers(url);
}
