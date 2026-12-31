import { useMemo } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Panel } from "@/components/panel";
import { RoadDayPlot } from "@/components/traffic/road-day-plot";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import { getLevelName } from "@/lib/congestion";
import { formatNumber, formatPercent } from "@/lib/format";
import { getClassLabel } from "@/lib/network";
import {
  formatSpread,
  getRoadLabel,
  listNamedRoads,
  type SegmentDay,
  type SimulatedRoad,
} from "@/lib/simulation";
import type { QueryResult } from "@/lib/use-query";

function Row({ label, children }: { label: string; children: string }) {
  return (
    <div className="flex justify-between gap-3 border-t border-line px-4 py-1.5">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-right font-semibold">{children}</dd>
    </div>
  );
}

function Day({ day, time }: { day: SegmentDay; time: string }) {
  const interval = day.intervals.find((entry) => entry.time === time);
  const enough = interval?.status === "speed";
  return (
    <>
      <div className="px-4 py-3">
        <p className="font-semibold">{getRoadLabel(day)}</p>
        <p className="text-xs text-ink-muted">
          {getClassLabel(day.road_class)}, {formatNumber(Math.round(day.length_m))} m
          segment, {day.oneway ? "one-way" : "both directions together"}
        </p>
      </div>
      {!interval ? (
        <p className="border-t border-line p-4 text-ink-muted">
          No result for this road: {day.problem ?? "no traffic was simulated"}.
        </p>
      ) : (
        <>
          <dl aria-label={`Simulated values at ${time}`}>
            <Row label={`Speed at ${time}`}>
              {enough ? `${formatSpread(interval.speed_kmh)} km/h` : "Too few vehicles"}
            </Row>
            {enough && interval.speed_ratio !== null && (
              <>
                <Row label="Share of free flow">{formatPercent(interval.speed_ratio)}</Row>
                <Row label="Congestion level">{getLevelName(interval.speed_ratio)}</Row>
              </>
            )}
            <Row label="Vehicles in 15 minutes">{formatSpread(interval.vehicles)}</Row>
            <Row label="Standing at the same time">
              {`${formatSpread(interval.queue_vehicles)} vehicles`}
            </Row>
            {interval.waiting_seconds !== null && (
              <Row label="Standing time per vehicle">
                {`${formatNumber(interval.waiting_seconds)} s`}
              </Row>
            )}
          </dl>
          <div className="space-y-2 border-t border-line pt-2 pb-3">
            <RoadDayPlot
              title={`Simulated speed on ${getRoadLabel(day)} by time of day`}
              axisLabel="Speed (km/h)"
              unit="km/h"
              color="var(--color-data-speed)"
              intervals={day.intervals}
              getValue={({ speed_kmh }) => speed_kmh}
              time={time}
              reference={
                day.free_flow_kmh === null
                  ? undefined
                  : { value: day.free_flow_kmh, label: "Free flow" }
              }
            />
            <RoadDayPlot
              title={`Simulated vehicles on ${getRoadLabel(day)} by time of day`}
              axisLabel="Vehicles / 15 min"
              unit="vehicles"
              color="var(--color-data-weekday)"
              intervals={day.intervals}
              getValue={({ vehicles }) => vehicles}
              time={time}
            />
            <p className="px-4 text-xs text-ink-muted">
              Average of the repetitions. The band shows ± one standard deviation between
              them, the vertical line the selected time. Speeds are left out where there
              are too few vehicles.
            </p>
          </div>
        </>
      )}
    </>
  );
}

interface RoadPanelProps {
  roads: SimulatedRoad[];
  selected: number | null;
  /** Null until a road is selected. */
  result: QueryResult<SegmentDay> | null;
  time: string;
  onSelect: (id: number) => void;
}

export function RoadPanel({ roads, selected, result, time, onSelect }: RoadPanelProps) {
  const named = useMemo(() => listNamedRoads(roads), [roads]);
  const name = roads.find(({ id }) => id === selected)?.name;
  // The map can select any segment of a road, the list only its longest one.
  const listed = named.find((road) => road.name === name)?.id ?? "";
  return (
    <Panel title="Day of a road" aside={<SimulatedLabel />}>
      <div className="border-b border-line px-4 py-2">
        <select
          aria-label="Road"
          value={listed}
          onChange={(event) => onSelect(Number(event.target.value))}
          className="h-8 w-full rounded-md border border-line bg-white px-2"
        >
          <option value="" disabled>
            {selected === null ? "Choose a road by name" : "Unnamed road"}
          </option>
          {named.map((road) => (
            <option key={road.id} value={road.id}>
              {road.name}
            </option>
          ))}
        </select>
      </div>
      {result ? (
        <QueryContent
          result={result}
          subject="day of the road"
          skeletonClass="m-4 min-h-96 flex-1"
        >
          {(day) => <Day day={day} time={time} />}
        </QueryContent>
      ) : (
        <p className="p-4 text-ink-muted">
          Select a road on the map, in the list of slowest roads or by its name to see its
          simulated day.
        </p>
      )}
    </Panel>
  );
}
