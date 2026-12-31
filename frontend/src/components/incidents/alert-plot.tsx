"use client";

import {
  CartesianGrid,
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
import type { AlertDetails } from "@/lib/alerts";
import { formatClock, formatDecimal } from "@/lib/format";
import { formatMinutes, toMinutes } from "@/lib/simulation";

const ACTUAL = "var(--color-data-speed)";
const NORMAL = "var(--color-data-weekend)";
const NORMAL_DASH = "6 3";
const LOW_DASH = "2 3";
const MINUTE_MS = 60_000;
const SPEED_STEP_KMH = 30;
const MOST_TICKS = 6;

/** Steps that fall on usual clock times, in minutes. */
const TICK_STEPS = [30, 60, 120, 180, 240, 360, 720, 1440];

export function AlertPlotLegend() {
  const entries = [
    { label: "Actual speed", color: ACTUAL },
    { label: "Normal speed", color: NORMAL, dash: NORMAL_DASH },
    { label: "Rarely slower than", color: NORMAL, dash: LOW_DASH },
  ];
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {entries.map(({ label, color, dash }) => (
        <li key={label} className="flex items-center gap-2">
          <svg aria-hidden="true" width="22" height="2">
            <line x2="22" y1="1" y2="1" strokeWidth="2" stroke={color} strokeDasharray={dash} />
          </svg>
          {label}
        </li>
      ))}
      <li className="flex items-center gap-2">
        <span aria-hidden="true" className="h-3 w-4 border border-line bg-page" />
        Alert
      </li>
    </ul>
  );
}

/** Minutes on one axis, whether the alert has dates or only times of a simulated day. */
export function getAxis(details: AlertDetails) {
  const zone = details.time_zone ?? undefined;
  const toAxis = (at: string | null, time: string | null) =>
    at ? Date.parse(at) / MINUTE_MS : toMinutes(time ?? "00:00");
  const format = (value: number) =>
    details.started_at
      ? formatClock(new Date(value * MINUTE_MS), zone)
      : formatMinutes(value);
  return { toAxis, format };
}

/** Whole clock times in the local time of the data. */
export function getTicks(first: number, last: number, format: (value: number) => string) {
  const step =
    TICK_STEPS.find((minutes) => (last - first) / minutes <= MOST_TICKS) ??
    TICK_STEPS[TICK_STEPS.length - 1];
  const start = first + ((step - (toMinutes(format(first)) % step)) % step);
  const ticks = [];
  for (let tick = start; tick <= last; tick += step) ticks.push(tick);
  return ticks;
}

export function AlertPlot({ details }: { details: AlertDetails }) {
  const { toAxis, format } = getAxis(details);
  const rows = details.series.map((point) => ({
    minute: toAxis(point.at, point.time),
    actual: point.actual_kmh,
    normal: point.normal_kmh,
    low: point.normal_low_kmh,
  }));
  const [first, last] = [rows[0].minute, rows[rows.length - 1].minute];
  const start = toAxis(details.started_at, details.start_time);
  const end = toAxis(details.ended_at, details.end_time);
  const detected = toAxis(details.detected_at, details.detected_time);
  const highest = Math.max(...rows.map((row) => Math.max(row.actual ?? 0, row.normal ?? 0)));
  const steps = Math.max(Math.ceil(highest / SPEED_STEP_KMH), 2);
  const lineProps = { type: "linear", dot: false, isAnimationActive: false } as const;

  return (
    <ResponsiveContainer width="100%" height={248}>
      <LineChart
        data={rows}
        title={`Actual and normal speed at ${details.sites[0]?.name ?? details.place}`}
        margin={{ top: 20, right: 16, bottom: 16, left: 0 }}
      >
        <ReferenceArea
          x1={Math.max(start, first)}
          x2={Math.min(end, last)}
          fill="var(--color-page)"
          fillOpacity={1}
          stroke="var(--color-line)"
        />
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="minute"
          type="number"
          domain={[first, last]}
          ticks={getTicks(first, last, format)}
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          tickFormatter={format}
          label={{
            value: details.started_at ? "Local time in California" : "Time of the simulated day",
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
          x={detected}
          stroke="var(--color-ink-muted)"
          label={{ value: "Noticed", position: "top", ...axisText }}
        />
        <Tooltip
          isAnimationActive={false}
          cursor={{ stroke: "var(--color-ink-muted)", strokeWidth: 1 }}
          content={({ active, label }) => {
            const row = rows.find(({ minute }) => minute === Number(label));
            if (!active || !row) return null;
            const show = (speed: number | null, empty: string) =>
              speed === null ? empty : `${formatDecimal(speed)} km/h`;
            return (
              <ChartTooltip
                title={format(row.minute)}
                rows={[
                  {
                    label: "actual",
                    color: ACTUAL,
                    value: show(row.actual, "No usable speed"),
                  },
                  { label: "normal", color: NORMAL, value: show(row.normal, "Unknown") },
                ]}
              />
            );
          }}
        />
        <Line {...lineProps} dataKey="low" stroke={NORMAL} strokeWidth={1} strokeDasharray={LOW_DASH} />
        <Line
          {...lineProps}
          dataKey="normal"
          stroke={NORMAL}
          strokeWidth={2}
          strokeDasharray={NORMAL_DASH}
        />
        <Line
          {...lineProps}
          dataKey="actual"
          stroke={ACTUAL}
          strokeWidth={2}
          // Keeps values between two gaps visible.
          dot={{ r: 1.5, fill: ACTUAL, strokeWidth: 0 }}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
