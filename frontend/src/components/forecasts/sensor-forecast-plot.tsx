"use client";

import {
  CartesianGrid,
  ErrorBar,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { axisText } from "@/components/analytics/profile-plot";
import type { SensorForecasts } from "@/lib/forecasts";
import { formatClock, formatDecimal } from "@/lib/format";

const OBSERVED = "var(--color-data-speed)";
const FORECAST = "var(--color-data-weekend)";
const LATER_DASH = "2 3";
const HOUR_MS = 3_600_000;
const SPEED_STEP_KMH = 30;

interface Row {
  time: number;
  recent?: number | null;
  afterwards?: number | null;
  forecast?: number;
  /** Distances from the forecast to the lower and upper limit. */
  interval?: [number, number];
  limits?: [number, number];
}

function buildRows({ recent, forecasts, afterwards }: SensorForecasts): Row[] {
  const rows = new Map<number, Row>();
  const add = (time: string, values: Omit<Row, "time">) => {
    const key = Date.parse(time);
    rows.set(key, { ...rows.get(key), time: key, ...values });
  };
  for (const { time, speed_kmh } of recent) add(time, { recent: speed_kmh });
  const last = recent.at(-1);
  // Joins the two lines at the time of the forecast.
  if (last) add(last.time, { afterwards: last.speed_kmh });
  for (const { time, speed_kmh } of afterwards) add(time, { afterwards: speed_kmh });
  for (const { target_at, speed_kmh, lower_kmh, upper_kmh } of forecasts) {
    add(target_at, {
      forecast: speed_kmh,
      interval: [speed_kmh - lower_kmh, upper_kmh - speed_kmh],
      limits: [lower_kmh, upper_kmh],
    });
  }
  return [...rows.values()].toSorted((a, b) => a.time - b.time);
}

export function SensorForecastLegend() {
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      <li className="flex items-center gap-2">
        <svg aria-hidden="true" width="18" height="2">
          <line x2="18" y1="1" y2="1" strokeWidth="2" stroke={OBSERVED} />
        </svg>
        Observed before
      </li>
      <li className="flex items-center gap-2">
        <svg aria-hidden="true" width="12" height="14" stroke={FORECAST}>
          <path d="M6 1V13M3 1H9M3 13H9" strokeWidth="1.5" />
          <circle cx="6" cy="7" r="3" fill={FORECAST} stroke="none" />
        </svg>
        Forecast with 80% interval
      </li>
      <li className="flex items-center gap-2">
        <svg aria-hidden="true" width="18" height="2">
          <line
            x2="18"
            y1="1"
            y2="1"
            strokeWidth="2"
            stroke={OBSERVED}
            strokeDasharray={LATER_DASH}
          />
        </svg>
        Observed afterwards
      </li>
    </ul>
  );
}

export function SensorForecastPlot({ data }: { data: SensorForecasts }) {
  const rows = buildRows(data);
  const issued = Date.parse(data.issued_at);
  const [first, last] = [rows[0].time, rows[rows.length - 1].time];
  const zone = data.time_zone;
  const highest = Math.max(
    ...rows.map((row) => Math.max(row.recent ?? 0, row.afterwards ?? 0, row.limits?.[1] ?? 0)),
  );
  // The same scale from zero for every sensor and time, so plots can be compared.
  const steps = Math.max(Math.ceil(highest / SPEED_STEP_KMH), 4);
  const hours = Array.from(
    { length: Math.round((last - first) / HOUR_MS) + 1 },
    (_, index) => first + index * HOUR_MS,
  );
  const lineProps = { type: "linear", dot: false, isAnimationActive: false } as const;

  return (
    <ResponsiveContainer width="100%" height={248}>
      <LineChart
        data={rows}
        title={`Observed and forecast speed at sensor ${data.sensor_id}`}
        margin={{ top: 20, right: 16, bottom: 16, left: 0 }}
      >
        <ReferenceArea x1={issued} x2={last} fill="var(--color-page)" fillOpacity={1} />
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="time"
          type="number"
          domain={[first, last]}
          ticks={hours}
          interval="equidistantPreserveStart"
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          tickFormatter={(time: number) => formatClock(new Date(time), zone)}
          label={{
            value: "Local time in California",
            position: "insideBottom",
            offset: -12,
            ...axisText,
          }}
        />
        <YAxis
          width={56}
          domain={[0, steps * SPEED_STEP_KMH]}
          ticks={Array.from({ length: steps + 1 }, (_, step) => step * SPEED_STEP_KMH)}
          interval={0}
          tick={axisText}
          tickLine={false}
          axisLine={false}
          label={{
            value: "Speed (km/h)",
            angle: -90,
            position: "insideLeft",
            offset: 8,
            style: { textAnchor: "middle" },
            ...axisText,
          }}
        />
        <ReferenceLine
          x={issued}
          stroke="var(--color-ink-muted)"
          label={{ value: "Forecast made", position: "top", ...axisText }}
        />
        <Tooltip
          isAnimationActive={false}
          cursor={{ stroke: "var(--color-ink-muted)", strokeWidth: 1 }}
          content={({ active, label }) => {
            const row = rows.find(({ time }) => time === Number(label));
            if (!active || !row) return null;
            const observed = row.time <= issued ? row.recent : row.afterwards;
            const entries = [
              {
                label: row.time <= issued ? "observed" : "observed afterwards",
                color: OBSERVED,
                value:
                  typeof observed === "number"
                    ? `${formatDecimal(observed)} km/h`
                    : "No usable reading",
              },
            ];
            if (row.forecast !== undefined && row.limits) {
              const [low, high] = row.limits.map(formatDecimal);
              entries.unshift({
                label: `forecast (${low} to ${high})`,
                color: FORECAST,
                value: `${formatDecimal(row.forecast)} km/h`,
              });
            }
            return (
              <ChartTooltip
                title={formatClock(new Date(row.time), zone)}
                rows={entries}
              />
            );
          }}
        />
        <Line {...lineProps} dataKey="recent" stroke={OBSERVED} strokeWidth={2} />
        <Line
          {...lineProps}
          dataKey="afterwards"
          stroke={OBSERVED}
          strokeWidth={2}
          strokeDasharray={LATER_DASH}
        />
        <Line
          {...lineProps}
          dataKey="forecast"
          stroke={FORECAST}
          strokeWidth={0}
          dot={{ r: 4, fill: FORECAST, stroke: "var(--color-white)", strokeWidth: 1 }}
        >
          <ErrorBar
            dataKey="interval"
            direction="y"
            width={4}
            stroke={FORECAST}
            strokeWidth={1.5}
            isAnimationActive={false}
          />
        </Line>
      </LineChart>
    </ResponsiveContainer>
  );
}
