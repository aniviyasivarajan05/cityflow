"use client";

import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { axisText } from "@/components/analytics/profile-plot";
import { formatNumber } from "@/lib/format";
import {
  formatMinutes,
  formatSpread,
  toMinutes,
  type SegmentInterval,
  type Spread,
} from "@/lib/simulation";

const TICK_HOURS = 4;

interface RoadDayPlotProps {
  title: string;
  /** Axis label with the unit. */
  axisLabel: string;
  unit: string;
  color: string;
  intervals: SegmentInterval[];
  getValue: (interval: SegmentInterval) => Spread;
  /** Selected time as HH:MM. */
  time: string;
  reference?: { value: number; label: string };
}

export function RoadDayPlot({
  title,
  axisLabel,
  unit,
  color,
  intervals,
  getValue,
  time,
  reference,
}: RoadDayPlotProps) {
  const rows = intervals.map((interval) => {
    const { mean, sd } = getValue(interval);
    const spread = sd ?? 0;
    return {
      minute: toMinutes(interval.time),
      mean,
      range: mean === null ? null : [Math.max(mean - spread, 0), mean + spread],
    };
  });
  const [first, last] = [rows[0].minute, rows[rows.length - 1].minute];
  const start = Math.ceil(first / 60 / 2) * 120;
  const ticks = [];
  for (let tick = start; tick <= last; tick += TICK_HOURS * 60) ticks.push(tick);

  return (
    <ResponsiveContainer width="100%" height={176}>
      <ComposedChart data={rows} title={title} margin={{ top: 12, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="minute"
          type="number"
          domain={[first, last]}
          ticks={ticks}
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          tickFormatter={formatMinutes}
        />
        <YAxis
          width={56}
          domain={[0, "auto"]}
          tickCount={5}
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
        {reference && (
          <ReferenceLine
            y={reference.value}
            ifOverflow="extendDomain"
            stroke="var(--color-ink-muted)"
            strokeDasharray="4 3"
            label={{ value: reference.label, position: "insideBottomRight", ...axisText }}
          />
        )}
        <ReferenceLine x={toMinutes(time)} stroke="var(--color-brand)" strokeWidth={1.5} />
        <Tooltip
          isAnimationActive={false}
          cursor={{ stroke: "var(--color-ink-muted)", strokeWidth: 1 }}
          content={({ active, label }) => {
            const interval = intervals.find(({ time }) => toMinutes(time) === Number(label));
            if (!active || !interval) return null;
            const value = getValue(interval);
            return (
              <ChartTooltip
                title={interval.time}
                rows={[
                  {
                    label: "simulated",
                    color,
                    value:
                      value.mean === null
                        ? "Too few vehicles"
                        : `${formatSpread(value)} ${unit}`,
                  },
                ]}
              />
            );
          }}
        />
        <Area
          dataKey="range"
          stroke="none"
          fill={color}
          fillOpacity={0.2}
          isAnimationActive={false}
          activeDot={false}
        />
        <Line
          dataKey="mean"
          stroke={color}
          strokeWidth={2}
          // Keeps values between two gaps visible.
          dot={{ r: 1.5, fill: color, strokeWidth: 0 }}
          isAnimationActive={false}
        />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
