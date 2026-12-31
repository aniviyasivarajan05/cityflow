"use client";

import { ArrowUpDown, X } from "lucide-react";
import type { Map as MapLibreMap } from "maplibre-gl";
import { useCallback, useMemo, useRef, useState } from "react";
import { useTimeZone } from "@/components/city-provider";
import { ExternalLink } from "@/components/external-link";
import { Panel } from "@/components/panel";
import { Loading, RetryButton, Skeleton, Unavailable } from "@/components/request-state";
import { Directions } from "@/components/routes/directions";
import { PlaceField } from "@/components/routes/place-field";
import { RouteComparison } from "@/components/routes/route-comparison";
import { RouteMap, type MapMode } from "@/components/routes/route-map";
import { ApiError } from "@/lib/api";
import { formatLongDate } from "@/lib/format";
import {
  createQuery,
  getPlan,
  getRoutingInfo,
  MOST_CLOSURES,
  OBJECTIVES,
  type ClosedRoad,
  type Objective,
  type Place,
  type Position,
  type RoutePlan,
  type RoutingInfo,
} from "@/lib/routes";
import { useQuery, type QueryResult } from "@/lib/use-query";

const MODES: { key: MapMode; label: string }[] = [
  { key: "start", label: "Set start" },
  { key: "destination", label: "Set destination" },
  { key: "close", label: "Close a road" },
];
const TIME_NOTE = "Times are estimates without live traffic.";

const textButton =
  "h-8 cursor-pointer font-medium text-ink-muted underline-offset-4 hover:text-ink hover:underline disabled:cursor-default disabled:opacity-50 disabled:no-underline";

interface ChoiceProps<T extends string> {
  label: string;
  options: { key: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}

/** A row of buttons of which one is active. */
function Choice<T extends string>({ label, options, value, onChange }: ChoiceProps<T>) {
  return (
    <div
      role="group"
      aria-label={label}
      className="flex w-full overflow-hidden rounded-md border border-line"
    >
      {options.map((option) => (
        <button
          key={option.key}
          type="button"
          aria-pressed={value === option.key}
          onClick={() => onChange(option.key)}
          className="h-8 flex-1 cursor-pointer border-l border-line px-2 whitespace-nowrap -outline-offset-2 first:border-l-0 hover:bg-page aria-pressed:bg-ink aria-pressed:font-medium aria-pressed:text-white"
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

const describePosition = ({ latitude, longitude }: Position) =>
  `${latitude.toFixed(4)}° N, ${longitude.toFixed(4)}° E`;

interface ResultProps {
  /** Null while a place is missing. */
  result: QueryResult<RoutePlan> | null;
  selected: number;
  onSelect: (index: number) => void;
}

function Result({ result, selected, onSelect }: ResultProps) {
  if (!result) {
    return (
      <p className="p-4 text-ink-muted">
        Choose a start and a destination by road name or on the map.
      </p>
    );
  }
  if (result.status === "loading") {
    return (
      <Loading label="Planning routes…">
        <Skeleton className="m-4 h-32" />
      </Loading>
    );
  }
  if (result.status === "error") {
    const known = result.error instanceof ApiError;
    return (
      <div className="p-4">
        <div role="alert">
          <p className="font-semibold">
            {known ? "No route available" : "Routes unavailable"}
          </p>
          <p className="mt-1 mb-3 text-ink-muted">
            {known ? (result.error as ApiError).message : "The CityFlow API could not plan the route."}
          </p>
        </div>
        <RetryButton label="Plan again" onClick={result.retry} />
      </div>
    );
  }
  return (
    <div
      aria-busy={result.refreshing}
      className={`transition-opacity ${result.refreshing ? "opacity-50" : ""}`}
    >
      <p role="status" className="sr-only">
        {result.refreshing ? "Planning routes…" : `${result.data.routes.length} routes found`}
      </p>
      <RouteComparison plan={result.data} selected={selected} onSelect={onSelect} />
    </div>
  );
}

function Planner({ info }: { info: RoutingInfo }) {
  const [start, setStart] = useState<Place | null>(null);
  const [destination, setDestination] = useState<Place | null>(null);
  const [objective, setObjective] = useState<Objective>("fastest");
  const [closed, setClosed] = useState<ClosedRoad[]>([]);
  const [mode, setMode] = useState<MapMode>("start");
  const [choice, setChoice] = useState({ query: "", index: 0 });
  const [focus, setFocus] = useState<Position | null>(null);
  const map = useRef<MapLibreMap | null>(null);

  const query = createQuery(start, destination, objective, closed);
  const result = useQuery(query, getPlan);
  const plan = query !== null && result.status === "success" ? result.data : null;
  // Each plan begins with its best route.
  const selected =
    choice.query === query && plan && choice.index < plan.routes.length ? choice.index : 0;
  const route = plan?.routes[selected];
  const fixed = useMemo(
    () => (plan ? [plan.start.segment_id, plan.destination.segment_id] : []),
    [plan],
  );

  const pick = useCallback(
    (position: Position) => {
      const place = { ...position, label: describePosition(position) };
      if (mode === "start") {
        setStart(place);
        setMode("destination");
      } else {
        setDestination(place);
      }
    },
    [mode],
  );
  const closeRoad = useCallback((road: ClosedRoad) => {
    setClosed((roads) =>
      roads.length >= MOST_CLOSURES || roads.some(({ id }) => id === road.id)
        ? roads
        : [...roads, road],
    );
  }, []);
  const rememberMap = useCallback((created: MapLibreMap) => {
    map.current = created;
  }, []);

  function pickCentre() {
    const centre = map.current?.getCenter();
    if (centre) pick({ latitude: centre.lat, longitude: centre.lng });
  }

  function changeStart(place: Place | null) {
    setStart(place);
    setMode(place ? "destination" : "start");
  }

  function clear() {
    setStart(null);
    setDestination(null);
    setClosed([]);
    setMode("start");
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]">
      {/* On narrow screens the panels of both columns form one list, with the map second. */}
      <div className="flex min-w-0 flex-col gap-4 max-lg:contents">
        <div className="min-w-0 max-lg:order-1">
          <Panel
            title="Trip"
            aside={
              <button
                type="button"
                onClick={clear}
                disabled={!start && !destination && closed.length === 0}
                className={`${textButton} h-6 text-xs`}
              >
                Clear all
              </button>
            }
          >
            <div className="space-y-3 p-4">
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1 space-y-2">
                  <PlaceField label="Start" letter="A" place={start} onChange={changeStart} />
                  <PlaceField
                    label="Destination"
                    letter="B"
                    place={destination}
                    onChange={setDestination}
                  />
                </div>
                <button
                  type="button"
                  aria-label="Swap start and destination"
                  title="Swap start and destination"
                  disabled={!start && !destination}
                  onClick={() => {
                    setStart(destination);
                    setDestination(start);
                  }}
                  className="flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md border border-line hover:bg-page disabled:cursor-default disabled:opacity-50"
                >
                  <ArrowUpDown aria-hidden="true" className="size-4" strokeWidth={1.5} />
                </button>
              </div>
              <Choice
                label="Prefer"
                options={OBJECTIVES}
                value={objective}
                onChange={setObjective}
              />
              <p className="text-xs text-ink-muted">
                A road name stands for the middle of its longest part.
              </p>
            </div>
          </Panel>
        </div>
        <div className="min-w-0 max-lg:order-3">
          <Panel title="Routes">
            <p className="border-b border-line px-4 py-2 text-xs font-medium">{TIME_NOTE}</p>
            <Result
              result={query === null ? null : result}
              selected={selected}
              onSelect={(index) => setChoice({ query: query ?? "", index })}
            />
          </Panel>
        </div>
        {closed.length > 0 && (
          <div className="min-w-0 max-lg:order-4">
            <Panel
              title="Closed roads"
              aside={
                <button
                  type="button"
                  onClick={() => setClosed([])}
                  className={`${textButton} h-6 text-xs`}
                >
                  Open all
                </button>
              }
            >
              <ul>
                {closed.map(({ id, name }) => (
                  <li
                    key={id}
                    className="flex items-center justify-between gap-2 border-b border-line py-1 pr-2 pl-4 last:border-b-0"
                  >
                    <span className="min-w-0 truncate">{name}</span>
                    <button
                      type="button"
                      aria-label={`Open ${name} again`}
                      title="Open again"
                      onClick={() => setClosed((roads) => roads.filter((road) => road.id !== id))}
                      className="flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-ink-muted hover:bg-page hover:text-ink"
                    >
                      <X aria-hidden="true" className="size-4" strokeWidth={1.5} />
                    </button>
                  </li>
                ))}
              </ul>
              <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
                Closed for this comparison only, between two junctions.
              </p>
            </Panel>
          </div>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-4 max-lg:contents">
        <div className="min-w-0 max-lg:order-2">
          <Panel title={`Map of ${info.city}`}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-2">
              <div className="w-full sm:w-96">
                <Choice
                  label="Click on the map to"
                  options={MODES}
                  value={mode}
                  onChange={setMode}
                />
              </div>
              {mode !== "close" && (
                <button type="button" onClick={pickCentre} className={textButton}>
                  Use the centre of the map
                </button>
              )}
            </div>
            <div className="flex h-[24rem] flex-col lg:h-[36rem]">
              <RouteMap
                info={info}
                mode={mode}
                start={start}
                destination={destination}
                plan={plan}
                selected={selected}
                closed={closed}
                focus={focus}
                onPick={pick}
                onCloseRoad={closeRoad}
                onReady={rememberMap}
              />
            </div>
          </Panel>
        </div>
        {route && (
          <div className="min-w-0 max-lg:order-5">
            <Panel
              title={`Directions for route ${selected + 1}`}
              aside={<span className="text-xs text-ink-muted">{TIME_NOTE}</span>}
            >
              <Directions
                route={route}
                fixed={fixed}
                onShow={(step) => setFocus({ ...step.position })}
                onClose={(id, name) => closeRoad({ id, name })}
              />
            </Panel>
          </div>
        )}
      </div>
    </div>
  );
}

function SourceNote({ info }: { info: RoutingInfo }) {
  const { vehicle } = info;
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        Roads:{" "}
        <ExternalLink href="https://www.openstreetmap.org/copyright">
          © OpenStreetMap contributors
        </ExternalLink>
        , available under the Open Database Licence, processed by CityFlow.
      </p>
      <p>
        CO₂: estimate for comparison only, for an {vehicle.name.toLowerCase()} in the United
        Kingdom. Based on the{" "}
        <ExternalLink href={vehicle.source_url}>{vehicle.source}</ExternalLink>,{" "}
        {vehicle.source_licence}.
      </p>
    </footer>
  );
}

function Content({ result }: { result: QueryResult<RoutingInfo> }) {
  if (result.status === "loading") {
    return (
      <Loading label="Loading route planner…">
        <Skeleton className="h-[40rem]" />
      </Loading>
    );
  }
  if (result.status === "error") {
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Route planner unavailable"
          description={
            result.error instanceof ApiError
              ? result.error.message
              : "The CityFlow API could not be reached."
          }
          retryLabel="Try again"
          onRetry={result.retry}
        />
      </div>
    );
  }
  return (
    <>
      <Planner info={result.data} />
      <SourceNote info={result.data} />
    </>
  );
}

export function RoutePlanner() {
  const result = useQuery("info", getRoutingInfo);
  const timeZone = useTimeZone();
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[22px] leading-8 font-semibold">Route Planner</h1>
        <p className="mt-1 text-ink-muted">
          Compare routes by car and see what a road closure changes.
          {result.status === "success" &&
            ` OpenStreetMap data from ${formatLongDate(result.data.data_date, timeZone)}.`}
        </p>
      </div>
      <Content result={result} />
    </div>
  );
}
