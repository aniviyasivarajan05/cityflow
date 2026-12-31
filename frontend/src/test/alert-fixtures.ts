import type { Alert, AlertDetails, AlertPoint, SourceInfo, Status } from "@/lib/alerts";

const COUNTS: SourceInfo["counts"] = {
  kind: { sudden_drop: 10, unusual_congestion: 1, missing_data: 0, stuck_sensor: 1 },
  severity: { low: 1, medium: 10, high: 1 },
  status: { new: 12, confirmed: 0, dismissed: 0, closed: 0 },
};

export const alertsInfo: { sources: SourceInfo[] } = {
  sources: [
    {
      source: "historical_replay",
      version: "a",
      total: 12,
      counts: COUNTS,
      first_date: "2017-05-25",
      last_date: "2017-06-30",
      simulated_days: null,
      data: {
        name: "PEMS-BAY",
        licence: "CC BY 4.0",
        licence_url: "https://licence.test",
        source_url: "https://source.test",
      },
      historical: {
        artificial_events: 22724,
        share_found: 0.66,
        median_delay_minutes: 15,
        alerts_per_sensor_day: 0.1406,
        by_size: { small: 0.3976, medium: 0.7253, large: 0.8568 },
      },
      simulated: null,
    },
    {
      source: "simulated",
      version: "b",
      total: 1,
      counts: COUNTS,
      first_date: null,
      last_date: null,
      simulated_days: [201, 202],
      data: null,
      historical: null,
      simulated: { incidents: 15, found: 9, missed: 6, false_alerts: 4, normal_days: 10 },
    },
  ],
};

const FIGURES = {
  places: 1,
  duration_minutes: 45,
  free_flow_kmh: 110,
  lowest_speed_kmh: 37.5,
  normal_speed_kmh: 93.5,
};

/** Alerts of the replay, all starting at 17:00 in California. */
export const createAlert = (number: number, values: Partial<Alert> = {}): Alert => ({
  id: `alert-${number}`,
  source: "historical_replay",
  kind: "sudden_drop",
  severity: "medium",
  status: "new",
  level: "severe",
  place: `Freeway 101 north, sensor ${number}`,
  latitude: 37.3,
  longitude: -121.9,
  started_at: "2017-06-02T00:00:00Z",
  detected_at: "2017-06-02T00:15:00Z",
  ended_at: "2017-06-02T00:45:00Z",
  simulated_day: null,
  start_time: null,
  detected_time: null,
  end_time: null,
  detection_minutes: 15,
  reason: "The speed fell from about 99 to 38 km/h within 30 minutes.",
  figures: FIGURES,
  outdated: false,
  ...values,
});

export const alerts: Alert[] = [
  createAlert(1),
  createAlert(2, {
    kind: "stuck_sensor",
    severity: "low",
    level: null,
    longitude: -121.95,
    reason: "The sensor kept reporting exactly 105.7 km/h.",
    figures: { ...FIGURES, lowest_speed_kmh: null, normal_speed_kmh: null },
  }),
  ...Array.from({ length: 10 }, (_, index) => createAlert(index + 3)),
];

export const simulatedAlert: Alert = createAlert(50, {
  source: "simulated",
  place: "High Road and 1 more road",
  latitude: 10.52,
  longitude: 76.21,
  started_at: null,
  detected_at: null,
  ended_at: null,
  simulated_day: 201,
  start_time: "09:10",
  detected_time: "09:25",
  end_time: "09:55",
});

const toPoint = ({ id, kind, severity, status, place, latitude, longitude }: Alert): AlertPoint => ({
  id,
  kind,
  severity,
  status,
  place,
  latitude,
  longitude,
});
export const points = alerts.map(toPoint);

export function createDetails(alert: Alert): AlertDetails {
  const simulated = alert.source === "simulated";
  const site = {
    started_at: alert.started_at,
    ended_at: alert.ended_at,
    start_time: alert.start_time,
    end_time: alert.end_time,
  };
  return {
    ...alert,
    time_zone: simulated ? null : "America/Los_Angeles",
    interval_minutes: simulated ? 15 : 5,
    sites: simulated
      ? [2000, 2001].map((id) => ({
          ...site,
          id: String(id),
          name: "High Road",
          latitude: null,
          longitude: null,
          geometry: {
            type: "LineString" as const,
            coordinates: [
              [76.21, 10.52],
              [76.22, 10.52],
            ],
          },
        }))
      : [
          {
            ...site,
            id: "1",
            name: alert.place,
            latitude: alert.latitude,
            longitude: alert.longitude,
            geometry: null,
          },
        ],
    series: [0, 1, 2, 3].map((step) => ({
      at: simulated ? null : new Date(Date.UTC(2017, 5, 1, 23, 45 + 15 * step)).toISOString(),
      time: simulated ? `09:${String(15 * step).padStart(2, "0")}` : null,
      actual_kmh: step === 3 ? null : 90 - 20 * step,
      normal_kmh: 93,
      normal_low_kmh: 80,
    })),
    history: [],
  };
}

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status });
export const refuse = (message: string, status: number) =>
  json({ error: { code: "x", message, details: null } }, status);

/** Answers like the API and remembers changes of the status. */
export function createApi() {
  const all = [...alerts, simulatedAlert].map(createDetails);
  return async (address: string, options?: RequestInit): Promise<Response> => {
    const url = new URL(address);
    const path = url.pathname.replace("/api/v1/alerts", "");
    const get = (name: string) => url.searchParams.get(name);
    if (path === "/info") return json(alertsInfo);
    if (path === "" || path === "/points") {
      const found = all.filter(
        (alert) =>
          alert.source === get("source") &&
          (["kind", "severity", "status"] as const).every(
            (name) => !get(name) || alert[name] === get(name),
          ),
      );
      if (path) return json({ source: get("source"), points: found.map(toPoint) });
      const offset = Number(get("offset"));
      return json({
        time_zone: get("source") === "simulated" ? null : "America/Los_Angeles",
        total: found.length,
        offset,
        alerts: found.slice(offset, offset + Number(get("limit"))),
      });
    }
    const alert = all.find(({ id }) => id === path.split("/")[1]);
    if (!alert) return refuse("There is no such alert", 404);
    if (options?.method === "POST") {
      const { status, note } = JSON.parse(String(options.body)) as {
        status: Status;
        note?: string;
      };
      alert.history = [
        {
          from_status: alert.status,
          to_status: status,
          note: note ?? null,
          changed_at: "2026-01-02T10:00:00Z",
        },
        ...alert.history,
      ];
      alert.status = status;
    }
    return json(alert);
  };
}
