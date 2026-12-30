"use client";

import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatClock, formatDate, formatNumber, getZoneLabel } from "@/lib/format";

export interface Series<T> {
  key: keyof T & string;
  label: string;
  unit: string;
  color: string;
  shape: "line" | "bar";
}

interface PlotTooltipProps<T> {
  active?: boolean;
  label?: string | number;
  payload?: readonly { payload?: T }[];
  series: Series<T>[];
  timeZone?: string;
}

function PlotTooltip<T>({
  active,
  label,
  payload,
  series,
  timeZone,
}: PlotTooltipProps<T>) {
  const hour = payload?.[0]?.payload;
  if (!active || !hour || label === undefined || series.length === 0) {
    return null;
  }
  const time = String(label);

  return (
    <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-sm">
      <p className="text-ink-muted">
        {formatDate(time, timeZone)}, {formatClock(time, timeZone)}
      </p>
      {series.map(({ key, label, unit, color }) => (
        <p key={key} className="mt-1 flex items-center gap-2">
          <span className="h-0.5 w-3" style={{ background: color }} />
          <span className="font-semibold">
            {hour[key] === null
              ? "Not available"
              : `${formatNumber(Number(hour[key]))} ${unit}`}
          </span>
          <span className="text-ink-muted">{label}</span>
        </p>
      ))}
    </div>
  );
}

/** Every third hour on the city's clock, such as 12:00 and 15:00. */
function getAxisTimes(hours: { time: string }[], timeZone?: string): string[] {
  return hours
    .map(({ time }) => time)
    .filter((time) => parseInt(formatClock(time, timeZone), 10) % 3 === 0);
}

const axisText = { fill: "var(--color-ink-muted)", fontSize: 12 };

interface HourlyPlotProps<T> {
  /** Describes the plot to screen readers. */
  title: string;
  hours: T[];
  series: Series<T>[];
  axisLabel: string;
  /** Also sets the range of the value axis, which otherwise starts at zero. */
  ticks?: number[];
  height: number;
  timeZone?: string;
  /** Set to false when another plot below shares the same time axis. */
  showTimeAxis?: boolean;
  /** Plots with the same id highlight the same hour together. */
  syncId?: string;
  /** Defaults to the plotted series. An empty list shows the cursor alone. */
  tooltipSeries?: Series<T>[];
}

export function HourlyPlot<T extends { time: string }>({
  title,
  hours,
  series,
  axisLabel,
  ticks,
  height,
  timeZone,
  showTimeAxis = true,
  syncId,
  tooltipSeries = series,
}: HourlyPlotProps<T>) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart
        data={hours}
        syncId={syncId}
        title={title}
        margin={{ top: 8, right: 8, bottom: showTimeAxis ? 16 : 8, left: 0 }}
      >
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="time"
          scale="band"
          hide={!showTimeAxis}
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          tickFormatter={(time: string) => formatClock(time, timeZone)}
          ticks={getAxisTimes(hours, timeZone)}
          interval="equidistantPreserveStart"
          minTickGap={24}
          label={{
            value: `Local time (${getZoneLabel(hours[0].time, timeZone)})`,
            position: "insideBottom",
            offset: -12,
            ...axisText,
          }}
        />
        <YAxis
          width={56}
          domain={ticks ? [ticks[0], ticks[ticks.length - 1]] : [0, "auto"]}
          ticks={ticks}
          tickCount={4}
          interval={0}
          tick={axisText}
          tickLine={false}
          axisLine={false}
          tickFormatter={formatNumber}
          label={{
            value: axisLabel,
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
          content={(props) => (
            <PlotTooltip
              active={props.active}
              label={props.label}
              payload={props.payload}
              series={tooltipSeries}
              timeZone={timeZone}
            />
          )}
        />
        {series.map(({ key, label, color, shape }) =>
          shape === "bar" ? (
            <Bar
              key={key}
              dataKey={(hour: T) => hour[key]}
              name={label}
              fill={color}
              maxBarSize={16}
              radius={[2, 2, 0, 0]}
              isAnimationActive={false}
            />
          ) : (
            <Line
              key={key}
              dataKey={(hour: T) => hour[key]}
              name={label}
              type="linear"
              stroke={color}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, stroke: "var(--color-white)", strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ),
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
