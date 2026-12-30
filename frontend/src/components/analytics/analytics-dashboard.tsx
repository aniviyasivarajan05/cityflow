"use client";

import { History } from "lucide-react";
import { useState } from "react";
import { DistributionPlot } from "@/components/analytics/distribution-plot";
import { FilterBar } from "@/components/analytics/filter-bar";
import { Heatmap } from "@/components/analytics/heatmap";
import { KeyFigures } from "@/components/analytics/key-figures";
import { ProfileLegend, ProfilePlot, ProfileTable } from "@/components/analytics/profile-plot";
import { QueryContent } from "@/components/analytics/query-content";
import { ScaleLegend } from "@/components/analytics/scale-legend";
import { SensorMap } from "@/components/analytics/sensor-map";
import { SensorPanel } from "@/components/analytics/sensor-panel";
import { getMostCongested, SensorTable } from "@/components/analytics/sensor-table";
import { ExternalLink } from "@/components/external-link";
import { Panel } from "@/components/panel";
import {
  CONGESTION_STEPS,
  formatPeriod,
  getHeatmap,
  getProfile,
  getSensors,
  getSummary,
  MIN_COVERAGE,
  SPEED_RATIO_STEPS,
  toQuery,
  type Dataset,
  type Filters,
  type ProfileSeries,
  type Sensor,
  type Summary,
} from "@/lib/analytics";
import { formatNumber, formatPercent } from "@/lib/format";
import { useQuery } from "@/lib/use-query";

const isProfileEmpty = ({ series }: { series: ProfileSeries[] }) =>
  series.every(({ hours }) => hours.every((hour) => hour.average_speed_kmh === null));
const hasNoSpeeds = ({ sensors }: { sensors: Sensor[] }) =>
  sensors.every(({ average_speed_kmh }) => average_speed_kmh === null);

/** The comparison covers the whole period, so it is shown with that remark. */
function WeekdayDifference({ summary }: { summary: Summary }) {
  const speed = summary.full_period.weekday_weekend?.speed_kmh;
  if (!speed) return null;
  const [low, high] = speed.interval.map(Math.abs).toSorted((a, b) => a - b);
  return (
    <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
      {formatPeriod(summary.dataset)}: weekdays are{" "}
      {formatNumber(Math.abs(speed.difference))} km/h{" "}
      {speed.difference < 0 ? "slower" : "faster"} than weekends on average (95%
      confidence interval {formatNumber(low)} to {formatNumber(high)} km/h).
    </p>
  );
}

function DatasetNote({ dataset }: { dataset: Dataset }) {
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        Congested means slower than {formatPercent(dataset.congestion_ratio)} of the
        free-flow speed of a sensor, which is the {dataset.free_flow_percentile}th
        percentile of its speeds from 22:00 to 05:00. Filled, invalid and duplicated
        readings are left out. Weekdays include public holidays.
      </p>
      <p>
        Traffic: <ExternalLink href={dataset.source_url}>{dataset.name}</ExternalLink>{" "}
        by Semin Kwak (
        <ExternalLink href={dataset.licence_url}>{dataset.licence}</ExternalLink>),
        cleaned and aggregated by CityFlow. Map:{" "}
        <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
        <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>
        , data from{" "}
        <ExternalLink href="https://www.openstreetmap.org/copyright">
          OpenStreetMap
        </ExternalLink>
        .
      </p>
    </footer>
  );
}

export function AnalyticsDashboard() {
  const [filters, setFilters] = useState<Filters>({ dayType: "all" });
  const [chosen, setChosen] = useState<string | null>(null);
  const query = toQuery(filters);
  const summary = useQuery(query, getSummary);
  const profile = useQuery(query, getProfile);
  const heatmap = useQuery(query, getHeatmap);
  const sensors = useQuery(query, getSensors);

  const dataset = summary.status === "success" ? summary.data.dataset : undefined;
  const list = sensors.status === "success" ? sensors.data.sensors : [];
  const selected = chosen ?? getMostCongested(list)[0]?.sensor_id ?? null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-[22px] leading-8 font-semibold">Traffic Analytics</h1>
          <p className="flex items-center gap-1.5 rounded-md border border-line bg-white px-2 py-1 text-xs font-medium">
            <History aria-hidden="true" className="size-4" strokeWidth={1.5} />
            Historical data{dataset && `, ${formatPeriod(dataset)}`}
          </p>
        </div>
        <FilterBar filters={filters} dataset={dataset} onChange={setFilters} />
      </div>

      <KeyFigures result={summary} />

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Panel title="Average speed by sensor">
          <div className="flex h-[24rem] flex-col lg:h-[27rem]">
            <QueryContent
              result={sensors}
              subject="sensors"
              skeletonClass="flex-1"
              isEmpty={hasNoSpeeds}
            >
              {(data) => (
                <SensorMap
                  sensors={data.sensors}
                  selected={selected}
                  onSelect={setChosen}
                />
              )}
            </QueryContent>
          </div>
          <div className="border-t border-line px-4 py-2">
            <ScaleLegend
              title="Share of free-flow speed"
              steps={SPEED_RATIO_STEPS}
              emptyLabel="Too little data"
            />
          </div>
        </Panel>
        {selected ? (
          <SensorPanel
            sensorId={selected}
            query={query}
            sensors={list}
            onSelect={setChosen}
          />
        ) : (
          <Panel title="Hourly speed at sensor">
            <p className="p-4 text-ink-muted">No sensor selected.</p>
          </Panel>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel
          title="Hourly speed"
          aside={
            profile.status === "success" && (
              <ProfileLegend series={profile.data.series} />
            )
          }
        >
          <QueryContent
            result={profile}
            subject="hourly speeds"
            skeletonClass="m-4 h-68"
            isEmpty={isProfileEmpty}
          >
            {({ series }) => (
              <>
                <div className="px-2 py-2">
                  <ProfilePlot title="Hourly speed" series={series} height={272} />
                </div>
                <ProfileTable series={series} />
              </>
            )}
          </QueryContent>
          {summary.status === "success" && (
            <WeekdayDifference summary={summary.data} />
          )}
        </Panel>
        <Panel title="Congestion by weekday and hour">
          <QueryContent
            result={heatmap}
            subject="weekday and hour values"
            skeletonClass="m-4 h-68"
            isEmpty={({ cells }) =>
              cells.every(({ average_speed_kmh }) => average_speed_kmh === null)
            }
          >
            {({ cells }) => (
              <div className="space-y-4 px-4 py-3">
                <Heatmap cells={cells} />
                <ScaleLegend
                  title="Share of readings congested"
                  steps={CONGESTION_STEPS}
                />
              </div>
            )}
          </QueryContent>
        </Panel>
        <Panel title="Speed distribution">
          <QueryContent
            result={summary}
            subject="speed distribution"
            skeletonClass="m-4 h-68"
            isEmpty={({ speed_distribution }) => speed_distribution.length === 0}
          >
            {({ speed_distribution }) => (
              <div className="px-2 py-2">
                <DistributionPlot bins={speed_distribution} />
              </div>
            )}
          </QueryContent>
        </Panel>
        <Panel
          title="Most congested sensors"
          aside={
            <p className="text-xs text-ink-muted">
              At least {formatPercent(MIN_COVERAGE)} data coverage
            </p>
          }
        >
          <QueryContent
            result={sensors}
            subject="most congested sensors"
            skeletonClass="m-4 h-68"
            isEmpty={(data) => getMostCongested(data.sensors).length === 0}
          >
            {(data) => (
              <SensorTable
                sensors={data.sensors}
                selected={selected}
                onSelect={setChosen}
              />
            )}
          </QueryContent>
        </Panel>
      </div>

      {dataset && <DatasetNote dataset={dataset} />}
    </div>
  );
}
