"use client";

import { X } from "lucide-react";
import { useId, useMemo, useState, type FormEvent } from "react";
import { Choice } from "@/components/choice";
import { Panel } from "@/components/panel";
import {
  describeDirection,
  estimateMinutes,
  groupStreets,
  listTimes,
  type Closure,
  type Direction,
  type ScenarioRequest,
  type TwinInfo,
  type TwinRoad,
} from "@/lib/digital-twin";
import { formatNumber } from "@/lib/format";
import { getRoadLabel } from "@/lib/simulation";

const field =
  "mt-1 h-8 w-full min-w-0 rounded-md border border-line bg-white px-2 font-normal disabled:opacity-50";
const textButton =
  "h-6 cursor-pointer text-xs font-medium text-ink-muted underline-offset-4 hover:text-ink hover:underline disabled:cursor-default disabled:opacity-50 disabled:no-underline";

interface TimeFieldProps {
  label: string;
  times: string[];
  value: string;
  onChange: (value: string) => void;
}

function TimeField({ label, times, value, onChange }: TimeFieldProps) {
  return (
    <label className="block font-medium">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value)} className={field}>
        {times.map((time) => (
          <option key={time}>{time}</option>
        ))}
      </select>
    </label>
  );
}

interface RoadPickerProps {
  roads: TwinRoad[];
  closed: Set<number>;
  onToggle: (id: number) => void;
  onCloseAll: (ids: number[]) => void;
}

/** Closes roads by name, for use without the map. */
function RoadPicker({ roads, closed, onToggle, onCloseAll }: RoadPickerProps) {
  const [street, setStreet] = useState("");
  const streets = useMemo(() => groupStreets(roads), [roads]);
  const parts = streets.get(street) ?? [];
  return (
    <div>
      <label className="block font-medium">
        Find a road by name
        <select
          value={street}
          onChange={(event) => setStreet(event.target.value)}
          className={field}
        >
          <option value="">Choose a road</option>
          {[...streets.keys()].map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </label>
      {parts.length > 0 && (
        <div className="mt-2 rounded-md border border-line">
          <div className="flex items-center justify-between border-b border-line px-3 py-1">
            <p className="text-xs text-ink-muted">Parts between junctions</p>
            <button
              type="button"
              onClick={() => onCloseAll(parts.map(({ id }) => id))}
              className={textButton}
            >
              Close all parts
            </button>
          </div>
          <ul aria-label={`Parts of ${street}`} className="max-h-40 overflow-y-auto py-1">
            {parts.map(({ id, length_m }, index) => (
              <li key={id}>
                <label className="flex cursor-pointer items-center gap-2 px-3 py-1 hover:bg-page">
                  <input
                    type="checkbox"
                    checked={closed.has(id)}
                    onChange={() => onToggle(id)}
                    className="accent-ink"
                  />
                  Part {index + 1}, {formatNumber(Math.round(length_m))} m
                </label>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

interface ScenarioFormProps {
  info: TwinInfo;
  roads: TwinRoad[];
  closures: Closure[];
  onChange: (closures: Closure[]) => void;
  onToggle: (id: number) => void;
  onShow: (id: number) => void;
  /** Resolves once the scenario was accepted and rejects with an explanation. */
  onSubmit: (request: ScenarioRequest) => Promise<void>;
  sending: boolean;
  message: { kind: "error" | "note"; text: string } | null;
}

export function ScenarioForm(props: ScenarioFormProps) {
  const { info, roads, closures, onChange, onToggle, onShow, onSubmit, sending, message } = props;
  const { limits, levels } = info;
  const id = useId();
  const [name, setName] = useState("");
  const [level, setLevel] = useState(levels[0].key);
  const [times, setTimes] = useState({
    window_start: "17:00",
    window_end: "18:00",
    closure_start: "17:00",
    closure_end: "18:00",
  });
  const known = useMemo(() => new Map(roads.map((road) => [road.id, road])), [roads]);
  const closed = useMemo(() => new Set(closures.map((row) => row.segment_id)), [closures]);
  const allTimes = listTimes(limits.earliest_time, limits.latest_time);
  const inWindow = listTimes(times.window_start, times.window_end);
  const chosen = levels.find(({ key }) => key === level) ?? levels[0];
  const minutes = estimateMinutes(info, { ...times, level });

  function changeWindow(change: Partial<typeof times>) {
    const next = { ...times, ...change };
    // A new window starts with a closure over its whole length.
    setTimes({ ...next, closure_start: next.window_start, closure_end: next.window_end });
  }
  function closeAll(ids: number[]) {
    const added = ids.filter((number) => !closed.has(number));
    onChange([
      ...closures,
      ...added.map((segment_id): Closure => ({ segment_id, direction: "both" })),
    ]);
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const first = known.get(closures[0].segment_id)!;
    void onSubmit({
      name: name.trim() || `${getRoadLabel(first)} closed`,
      closures,
      ...times,
      level,
    });
  }

  return (
    <Panel
      title="New scenario"
      aside={
        <button
          type="button"
          onClick={() => onChange([])}
          disabled={closures.length === 0}
          className={textButton}
        >
          Open all roads
        </button>
      }
    >
      <form onSubmit={submit} className="space-y-4 p-4">
        <div>
          <p id={`${id}-closed`} className="font-medium">
            Closed roads
          </p>
          {closures.length === 0 ? (
            <p className="mt-1 text-ink-muted">
              Choose “Choose roads” above the map and click on a road, or find it by name.
            </p>
          ) : (
            <ul
              aria-labelledby={`${id}-closed`}
              className="mt-1 max-h-64 overflow-y-auto rounded-md border border-line"
            >
              {closures.map(({ segment_id, direction }) => {
                const road = known.get(segment_id);
                if (!road) return null;
                const label = getRoadLabel(road);
                return (
                  <li
                    key={segment_id}
                    className="flex items-center gap-1 border-b border-line py-1 pr-1 pl-3 last:border-b-0"
                  >
                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => onShow(segment_id)}
                        className="block max-w-full cursor-pointer truncate text-left font-medium underline underline-offset-2"
                      >
                        {label}
                      </button>
                      {road.directions.length > 1 ? (
                        <select
                          aria-label={`Closed direction of ${label}`}
                          value={direction}
                          onChange={(event) =>
                            onChange(
                              closures.map((row) =>
                                row.segment_id === segment_id
                                  ? { ...row, direction: event.target.value as Direction }
                                  : row,
                              ),
                            )
                          }
                          className="h-6 max-w-full rounded-sm border border-line bg-white text-xs"
                        >
                          {(["both", "forward", "backward"] as const).map((option) => (
                            <option key={option} value={option}>
                              {describeDirection(road, option)}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="text-xs text-ink-muted">
                          {describeDirection(road, "both")}, {Math.round(road.length_m)} m
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      aria-label={`Open ${label} again`}
                      title="Open again"
                      onClick={() => onToggle(segment_id)}
                      className="flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-ink-muted hover:bg-page hover:text-ink"
                    >
                      <X aria-hidden="true" className="size-4" strokeWidth={1.5} />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="mt-1 text-xs text-ink-muted">
            {closures.length} of at most {limits.most_closed_roads} road segments
          </p>
        </div>
        <RoadPicker roads={roads} closed={closed} onToggle={onToggle} onCloseAll={closeAll} />

        <div className="grid grid-cols-2 gap-x-3 gap-y-2">
          <TimeField
            label="Compare from"
            times={allTimes.slice(0, -1)}
            value={times.window_start}
            onChange={(window_start) => changeWindow({ window_start })}
          />
          <TimeField
            label="Compare until"
            times={allTimes.slice(1)}
            value={times.window_end}
            onChange={(window_end) => changeWindow({ window_end })}
          />
          <TimeField
            label="Closed from"
            times={inWindow.length > 1 ? inWindow.slice(0, -1) : [times.closure_start]}
            value={times.closure_start}
            onChange={(closure_start) => setTimes({ ...times, closure_start })}
          />
          <TimeField
            label="Closed until"
            times={inWindow.length > 1 ? inWindow.slice(1) : [times.closure_end]}
            value={times.closure_end}
            onChange={(closure_end) => setTimes({ ...times, closure_end })}
          />
        </div>
        <p className="text-xs text-ink-muted">
          The compared time lasts {limits.shortest_window_minutes} to{" "}
          {limits.longest_window_minutes} minutes of a simulated weekday.
        </p>

        <div>
          <p className="mb-1 font-medium">Demand level</p>
          <Choice label="Demand level" options={levels} value={level} onChange={setLevel} />
          <p className="mt-1 text-xs text-ink-muted">
            {chosen.description}. An assumption, not measured traffic.
          </p>
        </div>

        <label className="block font-medium">
          Name (optional)
          <input
            value={name}
            maxLength={100}
            onChange={(event) => setName(event.target.value)}
            className={field}
          />
        </label>

        <div>
          <button
            type="submit"
            disabled={closures.length === 0 || sending}
            className="h-9 w-full cursor-pointer rounded-md bg-ink px-3 font-medium text-white hover:bg-ink-muted disabled:cursor-default disabled:bg-line disabled:text-ink-muted"
          >
            {sending ? "Starting…" : "Start simulation"}
          </button>
          <p className="mt-1 text-xs text-ink-muted">
            {minutes === null
              ? "The expected time is known after the first scenario of this demand level."
              : `Expected time: about ${minutes} minutes, or about half if the same time and demand level were simulated before.`}
          </p>
        </div>
        {message && (
          <p
            role={message.kind === "error" ? "alert" : "status"}
            className={`rounded-md border px-3 py-2 ${message.kind === "error" ? "border-danger" : "border-line"}`}
          >
            {message.kind === "error" && <strong>Not started. </strong>}
            {message.text}
          </p>
        )}
      </form>
    </Panel>
  );
}
