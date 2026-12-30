"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import type { ProfileSeries } from "@/lib/analytics";
import { formatHour, formatNumber } from "@/lib/format";

const STYLES = {
  weekday: { label: "Weekdays", color: "var(--color-data-weekday)", dash: undefined },
  weekend: { label: "Weekends", color: "var(--color-data-weekend)", dash: "6 3" },
};
const SPEED_STEP_KMH = 30;
const AXIS_HOURS = [0, 3, 6, 9, 12, 15, 18, 21];
export const axisText = { fill: "var(--color-ink-muted)", fontSize: 12 };

export function ProfileLegend({ series }: { series: ProfileSeries[] }) {
  return (
    <ul aria-label="Legend" className="flex gap-4 text-xs">
      {series.map(({ day_type }) => (
        <li key={day_type} className="flex items-center gap-2">
          <svg aria-hidden="true" width="18" height="2">
            <line
              x2="18"
              y1="1"
              y2="1"
              strokeWidth="2"
              stroke={STYLES[day_type].color}
              strokeDasharray={STYLES[day_type].dash}
            />
          </svg>
          {STYLES[day_type].label}
        </li>
      ))}
    </ul>
  );
}

const showSpeed = (speed: number | null) =>
  speed === null ? "Not available" : formatNumber(speed);

export function ProfileTable({ series }: { series: ProfileSeries[] }) {
  return (
    <details className="border-t border-line text-xs">
      <summary className="cursor-pointer px-4 py-2 font-medium">Hourly values</summary>
      <div className="max-h-64 overflow-auto px-4 pb-3">
        <table className="w-full text-right">
          <caption className="sr-only">Average speed by hour</caption>
          <thead>
            <tr className="text-ink-muted">
              <th scope="col" className="py-1 text-left font-medium">
                Hour
              </th>
              {series.map(({ day_type }) => (
                <th key={day_type} scope="col" className="py-1 font-medium">
                  {STYLES[day_type].label} (km/h)
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: 24 }, (_, hour) => (
              <tr key={hour} className="border-t border-line">
                <th scope="row" className="py-1 text-left font-normal">
                  {formatHour(hour)}
                </th>
                {series.map(({ day_type, hours }) => (
                  <td key={day_type} className="py-1">
                    {showSpeed(hours[hour].average_speed_kmh)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

interface ProfilePlotProps {
  /** Describes the plot to screen readers. */
  title: string;
  series: ProfileSeries[];
  height: number;
}

export function ProfilePlot({ title, series, height }: ProfilePlotProps) {
  const rows = Array.from({ length: 24 }, (_, hour) => ({
    hour,
    ...Object.fromEntries(
      series.map(({ day_type, hours }) => [day_type, hours[hour].average_speed_kmh]),
    ),
  }));
  const highest = Math.max(
    ...series.flatMap(({ hours }) => hours.map((entry) => entry.average_speed_kmh ?? 0)),
  );
  // The same scale from zero for every selection and sensor, so plots can be compared
  // and small changes do not look large.
  const steps = Math.max(Math.ceil(highest / SPEED_STEP_KMH), 4);
  const ticks = Array.from({ length: steps + 1 }, (_, step) => step * SPEED_STEP_KMH);

  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart
        data={rows}
        title={title}
        margin={{ top: 8, right: 16, bottom: 16, left: 0 }}
      >
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="hour"
          type="number"
          domain={[0, 23]}
          ticks={AXIS_HOURS}
          interval="equidistantPreserveStart"
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          tickFormatter={formatHour}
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
          ticks={ticks}
          interval={0}
          tick={axisText}
          tickLine={false}
          axisLine={false}
          label={{
            value: "Average speed (km/h)",
            angle: -90,
            position: "insideLeft",
            offset: 8,
            style: { textAnchor: "middle" },
            ...axisText,
          }}
        />
        <Tooltip
          isAnimationActive={false}
          cursor={{ stroke: "var(--color-ink-muted)", strokeWidth: 1 }}
          content={({ active, label }) => {
            const hour = Number(label);
            if (!active || Number.isNaN(hour)) return null;
            return (
              <ChartTooltip
                title={`${formatHour(hour)} to ${formatHour((hour + 1) % 24)}`}
                rows={series.map(({ day_type, hours }) => {
                  const speed = hours[hour].average_speed_kmh;
                  return {
                    label: STYLES[day_type].label,
                    color: STYLES[day_type].color,
                    value:
                      speed === null ? "Not available" : `${formatNumber(speed)} km/h`,
                  };
                })}
              />
            );
          }}
        />
        {series.map(({ day_type }) => (
          <Line
            key={day_type}
            dataKey={day_type}
            name={STYLES[day_type].label}
            type="linear"
            stroke={STYLES[day_type].color}
            strokeWidth={2}
            strokeDasharray={STYLES[day_type].dash}
            dot={false}
            activeDot={{ r: 4, stroke: "var(--color-white)", strokeWidth: 2 }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
