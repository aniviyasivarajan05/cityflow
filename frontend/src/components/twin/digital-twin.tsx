"use client";

import { TriangleAlert } from "lucide-react";
import { useCallback, useMemo, useRef, useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Choice } from "@/components/choice";
import { useTimeZone } from "@/components/city-provider";
import { ExternalLink } from "@/components/external-link";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { ReplacedResults } from "@/components/traffic/replaced-results";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import { ScenarioForm } from "@/components/twin/scenario-form";
import { ScenarioTable } from "@/components/twin/scenario-list";
import {
  FiguresPanel,
  JunctionsPanel,
  LimitsPanel,
  OutcomesPanel,
  RoadChanges,
} from "@/components/twin/scenario-results";
import { TwinLegend, TwinMap, type TwinMapView } from "@/components/twin/twin-map";
import { ApiError } from "@/lib/api";
import {
  cancelScenario,
  createScenario,
  estimateMinutes,
  getScenario,
  getScenarios,
  getTwinInfo,
  getTwinRoads,
  isActive,
  WORKER_COMMAND,
  type Closure,
  type Scenario,
  type ScenarioDetails,
  type ScenarioRequest,
  type TwinInfo,
  type TwinRoad,
  type WorkerState,
} from "@/lib/digital-twin";
import { formatLongDate } from "@/lib/format";
import { toMinutes } from "@/lib/simulation";
import { useQuery, type QueryResult } from "@/lib/use-query";
import { useRequest } from "@/lib/use-request";

const ACTIVE_REFRESH_MS = 3000;
const IDLE_REFRESH_MS = 15_000;
const NO_CLOSURES: Closure[] = [];

const describeError = (error: unknown, fallback: string) =>
  error instanceof ApiError ? `${error.message.replace(/\.$/, "")}.` : fallback;

function WorkerNotice({ state }: { state: WorkerState }) {
  if (state === "running") return null;
  return (
    <div
      role="status"
      className="flex gap-3 rounded-md border border-warning bg-white px-4 py-3"
    >
      <TriangleAlert
        aria-hidden="true"
        className="mt-0.5 size-4 shrink-0 text-warning"
        strokeWidth={1.5}
      />
      <div className="min-w-0">
        <p className="font-semibold">
          {state === "stopped"
            ? "The simulation worker is not running"
            : "The simulation queue cannot be reached"}
        </p>
        <p className="text-ink-muted">
          {state === "stopped"
            ? "New scenarios wait until it is started. Earlier results stay available. Start it from the project folder:"
            : "Redis does not answer, so no scenario can be started. Earlier results stay available."}
        </p>
        {state === "stopped" && (
          <code className="mt-1 block overflow-x-auto text-xs">{WORKER_COMMAND}</code>
        )}
      </div>
    </div>
  );
}

interface ProgressProps {
  scenario: Scenario;
  info: TwinInfo;
  worker: WorkerState;
  onCancel: () => void;
  onRetry: () => void;
}

function Progress({ scenario, info, worker, onCancel, onRetry }: ProgressProps) {
  const { state, progress, step, error, cancel_requested } = scenario;
  const minutes = estimateMinutes(info, scenario);
  const percent = Math.round(progress * 100);
  if (state === "failed" || state === "cancelled") {
    return (
      <div className="p-4">
        <p className="font-semibold">
          {state === "failed" ? "The simulation failed" : "The simulation was cancelled"}
        </p>
        <p className="mt-1 mb-3 text-ink-muted">
          {error ? `${error}.` : "There are no results for this scenario."}
        </p>
        <button
          type="button"
          onClick={onRetry}
          className="h-8 cursor-pointer rounded-md border border-line px-3 font-medium hover:bg-page"
        >
          Run it again
        </button>
      </div>
    );
  }
  const waiting = state === "queued";
  const status = cancel_requested
    ? "Stopping the simulation"
    : waiting
      ? worker === "running"
        ? "Waiting for the scenarios before it"
        : "Waiting for the simulation worker"
      : (step ?? "Running");
  return (
    <div className="p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="font-semibold">
          {status}
        </p>
        <button
          type="button"
          onClick={onCancel}
          disabled={cancel_requested}
          className="h-8 cursor-pointer rounded-md border border-line px-3 font-medium hover:bg-page disabled:cursor-default disabled:opacity-50"
        >
          Cancel simulation
        </button>
      </div>
      <div className="mt-2 flex items-center gap-3">
        <div
          role="progressbar"
          aria-label="Progress of the simulation"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="h-2 min-w-0 flex-1 overflow-hidden rounded-sm bg-line"
        >
          <div className="h-full bg-ink" style={{ width: `${percent}%` }} />
        </div>
        <span className="w-10 text-right">{percent}%</span>
      </div>
      <p className="mt-2 text-xs text-ink-muted">
        {minutes === null
          ? "The expected time is not known yet."
          : `Expected time once started: about ${minutes} minutes or less.`}{" "}
        The simulation ends after {info.limits.time_limit_minutes} minutes at the latest. You
        can leave this page meanwhile.
      </p>
    </div>
  );
}

const VIEWS: { key: TwinMapView; label: string }[] = [
  { key: "edit", label: "Choose roads" },
  { key: "before", label: "Before" },
  { key: "after", label: "After" },
  { key: "difference", label: "Difference" },
];

interface ResultsProps {
  scenario: Scenario;
  details: QueryResult<ScenarioDetails>;
  info: TwinInfo;
  roads: Map<number, TwinRoad>;
  hours: number;
  onShow: (id: number) => void;
}

function Results({ scenario, details, info, roads, hours, onShow }: ResultsProps) {
  return (
    <section aria-label={`Results of ${scenario.name}`} className="space-y-4">
      <QueryContent
        result={details}
        subject="results"
        skeletonClass="h-96"
        isEmpty={({ results }) => results === null}
        emptyText="This scenario has no results."
      >
        {({ results }) =>
          results && (
            <div className="grid items-start gap-4 xl:grid-cols-2">
              <FiguresPanel results={results} />
              <OutcomesPanel results={results} info={info} />
              <RoadChanges
                title="Roads that gained the most traffic"
                empty="No road has clearly more traffic with the closure."
                note="These volumes may be more than narrow roads could carry in reality, because their widths and most numbers of lanes are assumed."
                ids={results.gained}
                {...{ results, roads, hours, onShow }}
              />
              <RoadChanges
                title="Open roads that lost the most traffic"
                empty="No open road has clearly less traffic with the closure."
                ids={results.lost}
                {...{ results, roads, hours, onShow }}
              />
              <JunctionsPanel results={results} />
              <LimitsPanel info={info} />
            </div>
          )
        }
      </QueryContent>
    </section>
  );
}

interface ExplorerProps {
  info: TwinInfo;
  roads: TwinRoad[];
  reloadInfo: () => void;
  /** Loads the settings and the roads again after they were replaced. */
  onReload: () => void;
}

function Explorer({ info, roads, reloadInfo, onReload }: ExplorerProps) {
  const [refreshMs, setRefreshMs] = useState(IDLE_REFRESH_MS);
  const list = useRequest(getScenarios, refreshMs);
  const [chosen, setChosen] = useState<string | null>(null);
  const [view, setView] = useState<TwinMapView | null>(null);
  const [closures, setClosures] = useState<Closure[]>([]);
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState<{ kind: "error" | "note"; text: string } | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const mapPanel = useRef<HTMLDivElement>(null);
  const known = useMemo(() => new Map(roads.map((road) => [road.id, road])), [roads]);

  const data = list.state.status === "success" ? list.state.data : null;
  const scenarios = data?.scenarios ?? [];
  const wantedMs = scenarios.some(isActive) ? ACTIVE_REFRESH_MS : IDLE_REFRESH_MS;
  if (data && wantedMs !== refreshMs) setRefreshMs(wantedMs);
  const worker = data?.worker.state ?? null;
  // Shows a run in progress or a result at first, so the page is not empty. Outdated results
  // appear only on request.
  const scenario =
    scenarios.find(({ id }) => id === chosen) ??
    scenarios.find(({ state }) => state === "running") ??
    scenarios.find(({ state, outdated }) => state === "finished" && !outdated) ??
    null;
  const details = useQuery(
    scenario ? `${scenario.id}:${scenario.state}` : null,
    getScenario,
  );
  const results =
    details.status === "success" && details.data.scenario.id === scenario?.id
      ? details.data.results
      : null;
  const shownView: TwinMapView = results ? (view ?? "difference") : "edit";
  const hours = scenario
    ? (toMinutes(scenario.window_end) - toMinutes(scenario.window_start)) / 60
    : 1;

  const toggle = useCallback(
    (id: number) => {
      setMessage(null);
      setClosures((rows) =>
        rows.some(({ segment_id }) => segment_id === id)
          ? rows.filter(({ segment_id }) => segment_id !== id)
          : rows.length < info.limits.most_closed_roads
            ? [...rows, { segment_id: id, direction: "both" }]
            : rows,
      );
    },
    [info.limits.most_closed_roads],
  );
  const pick = useCallback(
    (id: number) => (shownView === "edit" ? toggle(id) : setHighlighted(id)),
    [shownView, toggle],
  );

  function changeClosures(next: Closure[]) {
    const most = info.limits.most_closed_roads;
    setMessage(
      next.length > most
        ? { kind: "note", text: `Only the first ${most} road segments were closed.` }
        : null,
    );
    setClosures(next.slice(0, most));
    if (next.length > closures.length) setView("edit");
  }
  function show(id: number) {
    setHighlighted(id);
    mapPanel.current?.scrollIntoView?.({ block: "nearest" });
  }
  function choose(id: string) {
    setChosen(id);
    setView("difference");
    setHighlighted(null);
    setCancelError(null);
  }

  async function start(request: ScenarioRequest) {
    setSending(true);
    setMessage(null);
    try {
      const created = await createScenario(request);
      const notes = [
        created.reused
          ? "The same scenario was added before, so its result is used."
          : "The scenario was added to the queue.",
        created.warning,
      ];
      setMessage({ kind: "note", text: notes.filter(Boolean).join(" ") });
      choose(created.scenario.id);
      list.refresh();
      reloadInfo();
    } catch (error) {
      setMessage({
        kind: "error",
        text: describeError(error, "The CityFlow API could not be reached."),
      });
    } finally {
      setSending(false);
    }
  }
  async function cancel(id: string) {
    setCancelError(null);
    try {
      await cancelScenario(id);
    } catch (error) {
      setCancelError(describeError(error, "The simulation could not be cancelled."));
    }
    list.refresh();
  }

  // The roads or the settings were replaced since the page was opened.
  if (data && data.version !== info.version) return <ReplacedResults onReload={onReload} />;

  const active = scenario !== null && scenario.state !== "finished";
  const mapClosures = shownView === "edit" ? closures : (scenario?.closures ?? NO_CLOSURES);
  return (
    <>
      {worker && <WorkerNotice state={worker} />}
      <div className="grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="min-w-0 max-lg:order-2">
          <ScenarioForm
            info={info}
            roads={roads}
            closures={closures}
            onChange={changeClosures}
            onToggle={(id) => {
              setView("edit");
              toggle(id);
            }}
            onShow={(id) => {
              setView("edit");
              show(id);
            }}
            onSubmit={start}
            sending={sending}
            message={message}
          />
        </div>
        <div className="flex min-w-0 flex-col gap-4 max-lg:contents">
          {scenario && (
            <div className="min-w-0 max-lg:order-3">
              <Panel title={scenario.name} aside={<SimulatedLabel />}>
                <p className="px-4 pt-3 text-ink-muted">
                  {scenario.example && <strong>Example, not an official plan. </strong>}
                  {scenario.closures.length} road segment
                  {scenario.closures.length === 1 ? "" : "s"} closed from{" "}
                  {scenario.closure_start} to {scenario.closure_end}, compared from{" "}
                  {scenario.window_start} to {scenario.window_end}, demand level{" "}
                  {info.levels.find(({ key }) => key === scenario.level)?.label ??
                    scenario.level}
                  .
                  {scenario.seconds !== null &&
                    ` The simulation took ${Math.max(1, Math.round(scenario.seconds / 60))} minutes.`}
                </p>
                {active ? (
                  <Progress
                    scenario={scenario}
                    info={info}
                    worker={worker ?? "unknown"}
                    onCancel={() => void cancel(scenario.id)}
                    onRetry={() => {
                      const { name, closures, level } = scenario;
                      const { closure_start, closure_end, window_start, window_end } = scenario;
                      const times = { closure_start, closure_end, window_start, window_end };
                      void start({ name, closures, level, ...times });
                    }}
                  />
                ) : (
                  <p className="px-4 pt-1 pb-3 text-xs text-ink-muted">
                    {scenario.outdated && (
                      <strong className="block text-sm text-warning">
                        Outdated. This result belongs to earlier roads or assumptions and must
                        not be compared with the other results.
                      </strong>
                    )}
                    {results &&
                      results.isolated.segments.length > 0 &&
                      `The closure cuts off ${results.isolated.segments.length} other road segments with ${(results.isolated.length_m / 1000).toFixed(1)} km.`}
                  </p>
                )}
                {cancelError && (
                  <p role="alert" className="px-4 pb-3">
                    {cancelError}
                  </p>
                )}
              </Panel>
            </div>
          )}
          <div ref={mapPanel} className="flex min-w-0 flex-1 flex-col max-lg:order-1">
            <Panel title="Map of central Thrissur" aside={<SimulatedLabel />}>
              <div className="border-b border-line px-4 py-2">
                <Choice
                  label="Show on the map"
                  options={VIEWS.map((option) => ({
                    ...option,
                    disabled: option.key !== "edit" && !results,
                  }))}
                  value={shownView}
                  onChange={setView}
                />
                <p className="mt-1 text-xs text-ink-muted">
                  {shownView === "edit"
                    ? "Click on a road to close it, and again to open it."
                    : `${scenario?.name}, ${scenario?.window_start} to ${scenario?.window_end}, in the simulation.`}
                </p>
              </div>
              <div className="flex h-[24rem] flex-col lg:h-[34rem]">
                <TwinMap
                  roads={roads}
                  closures={mapClosures}
                  view={shownView}
                  segments={results?.segments ?? []}
                  hours={hours}
                  highlighted={highlighted}
                  onPick={pick}
                />
              </div>
              <div className="border-t border-line px-4 py-2">
                <TwinLegend view={shownView} />
              </div>
            </Panel>
          </div>
        </div>
      </div>

      {scenario?.state === "finished" && (
        <Results
          scenario={scenario}
          details={details}
          info={info}
          roads={known}
          hours={hours}
          onShow={show}
        />
      )}
      {scenario?.state !== "finished" && <LimitsPanel info={info} />}

      <Panel title="Earlier scenarios" aside={<SimulatedLabel />}>
        {list.state.status === "loading" && (
          <Loading label="Loading scenarios…">
            <Skeleton className="m-4 h-32" />
          </Loading>
        )}
        {list.state.status === "error" && (
          <Unavailable
            title="Scenarios unavailable"
            description="The list of scenarios could not be loaded."
            retryLabel="Reload scenarios"
            onRetry={list.retry}
          />
        )}
        {list.state.status === "success" && (
          <>
            {list.state.stale && (
              <p role="status" className="border-b border-line px-4 py-2 text-xs">
                The latest state could not be loaded. The list may be out of date.
              </p>
            )}
            <ScenarioTable
              scenarios={scenarios}
              levels={info.levels}
              selected={scenario?.id ?? null}
              onSelect={choose}
            />
          </>
        )}
      </Panel>
    </>
  );
}

function SourceFooter({ info }: { info: TwinInfo }) {
  const timeZone = useTimeZone();
  return (
    <footer className="text-xs text-ink-muted">
      Roads:{" "}
      <ExternalLink href="https://www.openstreetmap.org/copyright">
        © OpenStreetMap contributors
      </ExternalLink>
      , available under the Open Database Licence, data from{" "}
      {formatLongDate(info.network_data_date, timeZone)}. Traffic simulated with{" "}
      <ExternalLink href="https://eclipse.dev/sumo/">
        {info.program ?? "Eclipse SUMO"}
      </ExternalLink>
      . Identifier of the simulated roads and settings: {info.version}.
    </footer>
  );
}

function Content() {
  const info = useQuery("info", getTwinInfo);
  const roads = useQuery("roads", getTwinRoads);
  function reload() {
    info.retry();
    roads.retry();
  }
  const failed = [info, roads].find(({ status }) => status === "error");
  if (failed?.status === "error") {
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Digital Twin unavailable"
          description={describeError(failed.error, "The Digital Twin could not be loaded.")}
          retryLabel="Reload Digital Twin"
          onRetry={reload}
        />
      </div>
    );
  }
  if (info.status !== "success" || roads.status !== "success") {
    return (
      <Loading label="Loading Digital Twin…">
        <Skeleton className="h-[40rem]" />
      </Loading>
    );
  }
  if (roads.data.roads.length === 0) {
    return (
      <p className="rounded-md border border-line bg-white p-4 text-ink-muted">
        The study area holds no roads.
      </p>
    );
  }
  return (
    <>
      <Explorer
        key={info.data.version}
        info={info.data}
        roads={roads.data.roads}
        reloadInfo={info.retry}
        onReload={reload}
      />
      <SourceFooter info={info.data} />
    </>
  );
}

export function DigitalTwin() {
  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-[22px] leading-8 font-semibold">Digital Twin</h1>
          <SimulatedLabel />
        </div>
        <p className="mt-1 max-w-4xl text-ink-muted">
          Close roads in the simulation of central Thrissur and compare the traffic with and
          without the closure. The results show what happens in the simulation. They are not a
          forecast of real traffic, and emergency vehicle access is not modelled.
        </p>
      </div>
      <Content />
    </div>
  );
}
