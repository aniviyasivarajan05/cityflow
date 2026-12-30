"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { axisText } from "@/components/analytics/profile-plot";
import type { SpeedBin } from "@/lib/analytics";
import { formatPercent } from "@/lib/format";

const LABEL_STEP_KMH = 20;
const SHARE_STEP = 0.1;

function describeShare(share: number): string {
  return share > 0 && share < 0.0005 ? "Below 0.1%" : formatPercent(share);
}

export function DistributionPlot({ bins }: { bins: SpeedBin[] }) {
  const steps = Math.ceil(Math.max(...bins.map(({ share }) => share)) / SHARE_STEP);
  const ticks = Array.from({ length: steps + 1 }, (_, step) => step * SHARE_STEP);

  return (
    <ResponsiveContainer width="100%" height={312}>
      <BarChart
        data={bins}
        title="Speed distribution"
        margin={{ top: 8, right: 16, bottom: 16, left: 0 }}
        barCategoryGap={1}
      >
        <CartesianGrid vertical={false} stroke="var(--color-line)" />
        <XAxis
          dataKey="from_kmh"
          ticks={bins
            .map(({ from_kmh }) => from_kmh)
            .filter((speed) => speed % LABEL_STEP_KMH === 0)}
          interval={0}
          tick={axisText}
          tickLine={false}
          axisLine={{ stroke: "var(--color-line)" }}
          label={{
            value: "Speed (km/h), in steps of 5",
            position: "insideBottom",
            offset: -12,
            ...axisText,
          }}
        />
        <YAxis
          width={56}
          domain={[0, steps * SHARE_STEP]}
          ticks={ticks}
          interval={0}
          tick={axisText}
          tickLine={false}
          axisLine={false}
          tickFormatter={formatPercent}
          label={{
            value: "Share of readings",
            angle: -90,
            position: "insideLeft",
            offset: 8,
            style: { textAnchor: "middle" },
            ...axisText,
          }}
        />
        <Tooltip
          isAnimationActive={false}
          cursor={{ fill: "var(--color-page)", stroke: "none" }}
          content={({ active, payload }) => {
            const bin: SpeedBin | undefined = payload?.[0]?.payload;
            if (!active || !bin) return null;
            return (
              <ChartTooltip
                title={`${bin.from_kmh} to ${bin.to_kmh} km/h`}
                rows={[{ label: "of readings", value: describeShare(bin.share) }]}
              />
            );
          }}
        />
        <Bar
          dataKey="share"
          name="Share of readings"
          fill="var(--color-data-speed)"
          radius={[2, 2, 0, 0]}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}
