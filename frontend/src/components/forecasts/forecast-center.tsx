"use client";

import { CarFront, Eye, Gauge, History, Target } from "lucide-react";
import { useMemo, useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { ScaleLegend } from "@/components/analytics/scale-legend";
import { SensorMap } from "@/components/analytics/sensor-map";
import { TrafficSource } from "@/components/analytics/traffic-source";
import { AccuracyPanel } from "@/components/forecasts/accuracy-panels";
import { LevelsPanel } from "@/components/forecasts/levels-panel";
import { FactorsPanel } from "@/components/forecasts/factors-panel";
import { ModelsPanel } from "@/components/forecasts/models-panel";
import { ReplayControls } from "@/components/forecasts/replay-controls";
import { SensorForecastPanel } from "@/components/forecasts/sensor-forecast-panel";
import { SlowdownTable } from "@/components/forecasts/slowdown-table";
import { Measurement } from "@/components/measurement";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { ApiError } from "@/lib/api";
import { RATIO_STEPS } from "@/lib/congestion";
import {
  getAccuracy,
  getComparison,
  getLevelAccuracy,
  getModel,
  getNetwork,
  getTimes,
  toLocalTimes,
  type AvailableTimes,
  type ModelInformation,
  type NetworkSnapshot,
  type SensorForecast,
} from "@/lib/forecasts";
import {
  formatClock,
  formatDecimal,
  formatLongDate,
  formatPercent,
  getZoneLabel,
} from "@/lib/format";
import { useQuery, type QueryResult } from "@/lib/use-query";

const DEFAULT_HORIZON = 30;
const EMPTY = "No forecasts are stored for this time.";
const note = "basis-full text-xs text-ink-muted";

const getClocks = ({ issued_at, target_at, time_zone }: NetworkSnapshot) =>
  [issued_at, target_at].map((time) => formatClock(time, time_zone));
const isEmpty = ({ sensors }: NetworkSnapshot) => sensors.length === 0;

function Snapshot({ snapshot }: { snapshot: NetworkSnapshot }) {
  const { summary, total } = snapshot;
  const [issued, target] = getClocks(snapshot);
  return (
    <dl className="grid flex-1 grid-cols-2 gap-px bg-line lg:grid-cols-4">
      <Measurement
        icon={Gauge}
        label="Average forecast speed"
        value={formatDecimal(summary.average_speed_kmh)}
        unit="km/h"
        className="min-w-0"
      >
        {summary.average_latest_kmh !== null && (
          <span className={note}>
            {formatDecimal(summary.average_latest_kmh)} km/h observed up to {issued}
          </span>
        )}
      </Measurement>
      <Measurement
        icon={CarFront}
        label="Expected to be congested"
        value={summary.congested_sensors}
        className="min-w-0"
      >
        <span className={note}>
          of {total} sensors at {target}
        </span>
      </Measurement>
      <Measurement
        icon={Eye}
        label="Congested afterwards"
        value={summary.compared_sensors ? summary.observed_congested_sensors : null}
        className="min-w-0"
      >
        {summary.compared_sensors > 0 && (
          <span className={note}>
            of {summary.compared_sensors} observed at {target}
          </span>
        )}
      </Measurement>
      <Measurement
        icon={Target}
        label="Average error afterwards"
        value={
          summary.mean_absolute_error_kmh === null
            ? null
            : formatDecimal(summary.mean_absolute_error_kmh)
        }
        unit={summary.mean_absolute_error_kmh === null ? undefined : "km/h"}
        className="min-w-0"
      >
        <span className={note}>this forecast only</span>
      </Measurement>
    </dl>
  );
}

const toMapSensors = (sensors: SensorForecast[]) =>
  sensors.map((sensor) => ({ ...sensor, average_speed_kmh: sensor.speed_kmh }));

function ForecastMap({
  snapshot,
  selected,
  onSelect,
}: {
  snapshot: NetworkSnapshot;
  selected: string | null;
  onSelect: (sensorId: string) => void;
}) {
  const sensors = useMemo(() => toMapSensors(snapshot.sensors), [snapshot]);
  return (
    <SensorMap
      sensors={sensors}
      selected={selected}
      onSelect={onSelect}
      speedLabel="forecast speed"
    />
  );
}

function ModelNote({ model }: { model: ModelInformation }) {
  const showDates = (dates: [string, string]) =>
    dates.map((date) => formatLongDate(date, "UTC").replace(/^\w+ /, "")).join(" to ");
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        {model.model_type} model {model.model_version}, data version{" "}
        {model.data_version}, trained on {showDates(model.training_period)} at{" "}
        {model.sensors} freeway sensors in the San Francisco Bay Area. The replay covers
        the test period from {showDates(model.test_period)}, which was not used for
        training. The model is not validated for any other place.
      </p>
      <p>
        Congested means slower than {formatPercent(model.congestion_ratio)} of the
        free-flow speed, which comes from the training period here and can differ
        slightly from Traffic Analytics. Filled, invalid and duplicated readings are
        never shown as observed speeds.
      </p>
      <TrafficSource source={model.source} />
    </footer>
  );
}

interface ReplayProps {
  available: AvailableTimes;
  model: QueryResult<ModelInformation>;
}

function Replay({ available, model }: ReplayProps) {
  const zone = available.time_zone;
  const times = useMemo(() => toLocalTimes(available.issued_at, zone), [available, zone]);
  const [issuedAt, setIssuedAt] = useState(available.default_issued_at);
  const [horizon, setHorizon] = useState(
    available.horizons_minutes.includes(DEFAULT_HORIZON)
      ? DEFAULT_HORIZON
      : available.horizons_minutes[0],
  );
  const [chosen, setChosen] = useState<string | null>(null);

  const current = Math.max(
    times.findIndex(({ time }) => time === issuedAt),
    0,
  );
  const issued = times[current].time;
  const network = useQuery(
    new URLSearchParams({ issued_at: issued, horizon: String(horizon) }).toString(),
    getNetwork,
  );
  const sensors = network.status === "success" ? network.data.sensors : [];
  const selected = chosen ?? sensors[0]?.sensor_id ?? null;
  const target = new Date(Date.parse(issued) + horizon * 60_000);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-md border border-line bg-white px-4 py-3">
        <p aria-live="polite">
          <span className="font-semibold">
            Forecast for {formatClock(target, zone)}, made at {formatClock(issued, zone)}
          </span>
          <span className="block text-xs text-ink-muted">
            {formatLongDate(issued, zone)}, local time in California (
            {getZoneLabel(issued, zone)})
          </span>
        </p>
        <ReplayControls
          times={times}
          current={current}
          horizons={available.horizons_minutes}
          horizon={horizon}
          onTimeChange={setIssuedAt}
          onHorizonChange={setHorizon}
        />
      </div>

      <section
        aria-label="Forecast summary"
        className="flex min-h-24 flex-col overflow-hidden rounded-md border border-line bg-white"
      >
        <QueryContent
          result={network}
          subject="forecast summary"
          skeletonClass="m-4 min-h-14 flex-1"
          isEmpty={isEmpty}
          emptyText={EMPTY}
        >
          {(snapshot) => <Snapshot snapshot={snapshot} />}
        </QueryContent>
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Panel title="Forecast speed by sensor">
          <div className="flex h-[24rem] flex-col lg:h-auto lg:min-h-[27rem] lg:flex-1">
            <QueryContent
              result={network}
              subject="map of forecasts"
              skeletonClass="flex-1"
              isEmpty={isEmpty}
              emptyText={EMPTY}
            >
              {(snapshot) => (
                <ForecastMap
                  snapshot={snapshot}
                  selected={selected}
                  onSelect={setChosen}
                />
              )}
            </QueryContent>
          </div>
          <div className="border-t border-line px-4 py-2">
            <ScaleLegend title="Share of free-flow speed" steps={RATIO_STEPS} />
          </div>
        </Panel>
        {selected ? (
          <SensorForecastPanel
            sensorId={selected}
            issuedAt={issued}
            horizon={horizon}
            sensorIds={sensors.map(({ sensor_id }) => sensor_id)}
            onSelect={setChosen}
          />
        ) : (
          <Panel title="Forecast at sensor">
            <p className="p-4 text-ink-muted">No sensor selected.</p>
          </Panel>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel
          title="Largest expected slowdowns"
          aside={
            <p className="text-xs text-ink-muted">
              Lowest share of free-flow speed, in km/h
            </p>
          }
        >
          <QueryContent
            result={network}
            subject="expected slowdowns"
            skeletonClass="m-4 h-68"
            isEmpty={isEmpty}
            emptyText={EMPTY}
          >
            {(snapshot) => {
              const [issuedClock, targetClock] = getClocks(snapshot);
              return (
                <SlowdownTable
                  sensors={snapshot.sensors}
                  issuedClock={issuedClock}
                  targetClock={targetClock}
                  selected={selected}
                  onSelect={setChosen}
                />
              );
            }}
          </QueryContent>
        </Panel>
        <FactorsPanel result={model} />
      </div>
    </>
  );
}

function ReplayContent({
  times,
  model,
}: {
  times: QueryResult<AvailableTimes>;
  model: QueryResult<ModelInformation>;
}) {
  if (times.status === "loading") {
    return (
      <Loading label="Loading forecasts…">
        <Skeleton className="h-16" />
        <Skeleton className="mt-4 h-24" />
        <Skeleton className="mt-4 h-[27rem]" />
      </Loading>
    );
  }
  if (times.status === "error" || times.data.issued_at.length === 0) {
    const reason =
      times.status === "error" && times.error instanceof ApiError
        ? `${times.error.message}.`
        : times.status === "error"
          ? "The forecasts could not be loaded."
          : "Forecasts have not been loaded.";
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Forecasts unavailable"
          description={reason}
          retryLabel="Reload forecasts"
          onRetry={times.retry}
        />
      </div>
    );
  }
  return <Replay available={times.data} model={model} />;
}

export function ForecastCenter() {
  const times = useQuery("times", getTimes);
  const model = useQuery("model", getModel);
  const accuracy = useQuery("accuracy", getAccuracy);
  const levels = useQuery("levels", getLevelAccuracy);
  const comparison = useQuery("comparison", getComparison);
  const ready = times.status === "success" && times.data.issued_at.length > 0;

  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-[22px] leading-8 font-semibold">Forecast Center</h1>
          <p className="flex items-center gap-1.5 rounded-md border border-line bg-white px-2 py-1 text-xs font-medium">
            <History aria-hidden="true" className="size-4" strokeWidth={1.5} />
            Historical replay
          </p>
        </div>
        <p className="mt-1 text-ink-muted">
          Past speed forecasts from 2017. Each one uses only data available at the
          selected time. Speeds observed afterwards are shown for comparison.
        </p>
      </div>
      <ReplayContent times={times} model={model} />
      {ready && (
        <AccuracyPanel
          result={accuracy}
          congestionRatio={
            model.status === "success" ? model.data.congestion_ratio : undefined
          }
        />
      )}
      {ready && <LevelsPanel result={levels} />}
      {ready && <ModelsPanel result={comparison} />}
      {ready && model.status === "success" && <ModelNote model={model.data} />}
    </div>
  );
}
