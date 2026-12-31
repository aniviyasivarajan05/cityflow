"use client";

import { CarFront, CircleStop, Gauge, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Measurement } from "@/components/measurement";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import {
  AssumptionsPanel,
  QualityPanel,
  SourceFooter,
} from "@/components/traffic/method-panel";
import { ReplacedResults } from "@/components/traffic/replaced-results";
import { RoadPanel } from "@/components/traffic/road-panel";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import { SlowestRoads } from "@/components/traffic/slowest-roads";
import { TimeControls } from "@/components/traffic/time-controls";
import { TrafficLegend, TrafficMap } from "@/components/traffic/traffic-map";
import { ApiError } from "@/lib/api";
import { formatDecimal, formatNumber, formatPercent } from "@/lib/format";
import {
  findSlowestTime,
  formatMinutes,
  getDay,
  getInfo,
  getRoads,
  getState,
  toMinutes,
  type NetworkState,
  type SimulatedRoad,
  type SimulationInfo,
  type Spread,
} from "@/lib/simulation";
import { useQuery } from "@/lib/use-query";

const PLAY_STEP_MS = 1000;
const note = "basis-full text-xs text-ink-muted";

const formatWhole = (value: number) => formatNumber(Math.round(value));

function SpreadNote({ spread, format }: { spread: Spread; format: (v: number) => string }) {
  return spread.sd === null ? null : (
    <span className={note}>± {format(spread.sd)} between repetitions</span>
  );
}

function KeyFigures({ state }: { state: NetworkState }) {
  const { speed_kmh, vehicles, queue_vehicles, congested_share } = state.summary;
  const figures = [
    {
      icon: Gauge,
      label: "Average speed",
      spread: speed_kmh,
      format: formatDecimal,
      unit: "km/h",
    },
    { icon: CarFront, label: "Vehicles on the roads", spread: vehicles, format: formatWhole },
    { icon: CircleStop, label: "Standing vehicles", spread: queue_vehicles, format: formatWhole },
    {
      icon: TriangleAlert,
      label: "Congested road length",
      spread: congested_share,
      format: formatPercent,
    },
  ];
  return (
    <dl className="grid flex-1 grid-cols-2 gap-px bg-line lg:grid-cols-4">
      {figures.map(({ icon, label, spread, format, unit }) => (
        <Measurement
          key={label}
          icon={icon}
          label={label}
          value={spread.mean === null ? null : format(spread.mean)}
          unit={spread.mean === null ? undefined : unit}
          className="min-w-0"
        >
          <SpreadNote spread={spread} format={format} />
        </Measurement>
      ))}
    </dl>
  );
}

interface ExplorerProps {
  info: SimulationInfo;
  roads: SimulatedRoad[];
  onReload: () => void;
}

function Explorer({ info, roads, onReload }: ExplorerProps) {
  const times = info.intervals.map(({ time }) => time);
  const [current, setCurrent] = useState(() => findSlowestTime(info.intervals));
  const [playing, setPlaying] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const time = times[current];
  const until = formatMinutes(toMinutes(time) + info.interval_minutes);
  const state = useQuery(time, getState);
  const day = useQuery(selected === null ? null : String(selected), getDay);

  const ready = state.status === "success" && !state.refreshing;
  const last = times.length - 1;
  // Stops at the end of the day and after a failed request.
  const running = playing && current < last && state.status !== "error";
  useEffect(() => {
    // Waits for the shown time to load, so slow connections skip nothing.
    if (!running || !ready) return;
    const timer = setTimeout(() => setCurrent(current + 1), PLAY_STEP_MS);
    return () => clearTimeout(timer);
  }, [running, ready, current]);

  function changePlaying(next: boolean) {
    if (next && current === last) setCurrent(0);
    setPlaying(next);
  }
  function changeTime(index: number) {
    setPlaying(false);
    setCurrent(index);
  }

  // Fading the content at every step of the playback would make it flicker.
  const shown =
    running && state.status === "success" ? { ...state, refreshing: false } : state;
  // The results were replaced since the page was opened.
  if ([state, day].some((r) => r.status === "success" && r.data.version !== info.version)) {
    return <ReplacedResults onReload={onReload} />;
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-md border border-line bg-white px-4 py-3">
        <p aria-live={running ? "off" : "polite"} className="w-44">
          <span className="block text-lg font-semibold">
            {time} to {until}
          </span>
          <span className="block text-xs text-ink-muted">Simulated weekday</span>
        </p>
        <div className="flex min-w-64 flex-1">
          <TimeControls
            times={times}
            current={current}
            playing={running}
            onChange={changeTime}
            onPlayingChange={changePlaying}
          />
        </div>
      </div>

      <section
        aria-label="Key figures"
        className="flex min-h-24 flex-col overflow-hidden rounded-md border border-line bg-white"
      >
        <QueryContent
          result={shown}
          subject="key figures"
          skeletonClass="m-4 min-h-14 flex-1"
        >
          {(data) => <KeyFigures state={data} />}
        </QueryContent>
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Panel title="Speed by road" aside={<SimulatedLabel />}>
          <div className="flex h-[26rem] flex-col lg:h-auto lg:min-h-[36rem] lg:flex-1">
            <QueryContent result={shown} subject="map of speeds" skeletonClass="flex-1">
              {({ segments }) => (
                <TrafficMap
                  area={info.area}
                  roads={roads}
                  segments={segments}
                  selected={selected}
                  onSelect={setSelected}
                />
              )}
            </QueryContent>
          </div>
          <div className="border-t border-line px-4 py-2">
            <TrafficLegend fewVehicles={info.few_vehicles} />
          </div>
        </Panel>
        <RoadPanel
          roads={roads}
          selected={selected}
          result={selected === null ? null : day}
          time={time}
          onSelect={setSelected}
        />
      </div>

      <div className="grid items-start gap-4 xl:grid-cols-2">
        <Panel title="Slowest roads" aside={<SimulatedLabel />}>
          <QueryContent
            result={shown}
            subject="slowest roads"
            skeletonClass="m-4 h-96"
            isEmpty={({ slowest }) => slowest.length === 0}
            emptyText="No road has enough vehicles at this time."
          >
            {(data) => <SlowestRoads state={data} selected={selected} onSelect={setSelected} />}
          </QueryContent>
        </Panel>
        <div className="flex min-w-0 flex-col gap-4">
          <QualityPanel info={info} />
          <AssumptionsPanel info={info} />
        </div>
      </div>
      <SourceFooter info={info} />
    </>
  );
}

function Content() {
  const info = useQuery("info", getInfo);
  const roads = useQuery("roads", getRoads);
  function reload() {
    info.retry();
    roads.retry();
  }
  const failed = [info, roads].find(({ status }) => status === "error");
  if (failed?.status === "error") {
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Simulated traffic unavailable"
          description={
            failed.error instanceof ApiError
              ? `${failed.error.message}.`
              : "The simulated traffic could not be loaded."
          }
          retryLabel="Reload simulated traffic"
          onRetry={reload}
        />
      </div>
    );
  }
  if (info.status !== "success" || roads.status !== "success") {
    return (
      <Loading label="Loading simulated traffic…">
        <Skeleton className="h-20" />
        <Skeleton className="mt-4 h-24" />
        <Skeleton className="mt-4 h-[36rem]" />
      </Loading>
    );
  }
  if (!info.refreshing && !roads.refreshing && info.data.version !== roads.data.version) {
    return <ReplacedResults onReload={reload} />;
  }
  if (info.data.intervals.length === 0 || roads.data.roads.length === 0) {
    return (
      <p className="rounded-md border border-line bg-white p-4 text-ink-muted">
        The simulation holds no results.
      </p>
    );
  }
  return (
    <Explorer
      key={info.data.version}
      info={info.data}
      roads={roads.data.roads}
      onReload={reload}
    />
  );
}

export function CityTraffic() {
  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-[22px] leading-8 font-semibold">City Traffic</h1>
          <SimulatedLabel />
        </div>
        <p className="mt-1 max-w-4xl text-ink-muted">
          A weekday in central Thrissur as a computer simulation. Vehicles and routes come
          from documented assumptions, because there are no traffic counts. The page does
          not show measured traffic and must not be used for travel decisions.
        </p>
      </div>
      <Content />
    </div>
  );
}
