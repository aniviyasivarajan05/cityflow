"use client";

import { CircleOff, Gauge, Route, Waypoints } from "lucide-react";
import { useCallback, useState } from "react";
import { ExternalLink } from "@/components/external-link";
import { Measurement } from "@/components/measurement";
import { JunctionList } from "@/components/network/junction-list";
import { ColoringSwitch, MapLegend } from "@/components/network/map-options";
import { ClassLengths, Exclusions, ValueSources } from "@/components/network/network-details";
import { NetworkMap, type Coloring } from "@/components/network/network-map";
import { RoadSearch } from "@/components/network/road-search";
import { SegmentPanel } from "@/components/network/segment-panel";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { useTimeZone } from "@/components/city-provider";
import { ApiError } from "@/lib/api";
import { formatLongDate, formatNumber, formatPercent } from "@/lib/format";
import {
  getJunctions,
  getSegment,
  getSummary,
  ROAD_GROUPS,
  type ImportantJunction,
  type NetworkSummary,
  type Road,
  type RoadGroup,
} from "@/lib/network";
import { useQuery, type QueryResult } from "@/lib/use-query";

const NO_JUNCTIONS: ImportantJunction[] = [];
const note = "basis-full text-xs text-ink-muted";

function KeyFigures({ summary }: { summary: NetworkSummary }) {
  return (
    <section
      aria-label="Key figures"
      className="overflow-hidden rounded-md border border-line bg-white"
    >
      <dl className="grid grid-cols-2 gap-px bg-line lg:grid-cols-4">
        <Measurement
          icon={Route}
          label="Road length"
          value={formatNumber(Math.round(summary.length_km))}
          unit="km"
          className="min-w-0"
        >
          <span className={note}>
            {formatNumber(Math.round(summary.oneway_length_km))} km of it one-way
          </span>
        </Measurement>
        <Measurement
          icon={Waypoints}
          label="Junctions"
          value={summary.junctions}
          className="min-w-0"
        >
          <span className={note}>{formatNumber(summary.segments)} road segments</span>
        </Measurement>
        <Measurement
          icon={CircleOff}
          label="Dead ends"
          value={summary.dead_ends}
          className="min-w-0"
        >
          <span className={note}>where a road ends</span>
        </Measurement>
        <Measurement
          icon={Gauge}
          label="Speed limits mapped"
          value={formatPercent(summary.sources.speed.mapped_length_share)}
          className="min-w-0"
        >
          <span className={note}>of the length, all others assumed</span>
        </Measurement>
      </dl>
    </section>
  );
}

function Explorer({ summary }: { summary: NetworkSummary }) {
  const [groups, setGroups] = useState<RoadGroup[]>(ROAD_GROUPS.map(({ key }) => key));
  const [coloring, setColoring] = useState<Coloring>("class");
  const [segmentId, setSegmentId] = useState<number | null>(null);
  const [road, setRoad] = useState<Road | null>(null);
  const [junctionId, setJunctionId] = useState<number | null>(null);
  const segment = useQuery(segmentId === null ? null : String(segmentId), getSegment);
  const junctions = useQuery("junctions", getJunctions);

  const selectRoad = useCallback((next: Road | null) => {
    setRoad(next);
    // Also makes the details of a road available without a pointer.
    setSegmentId(next?.longest_segment_id ?? null);
    if (next) {
      setJunctionId(null);
      setGroups((shown) =>
        shown.includes(next.road_group) ? shown : [...shown, next.road_group],
      );
    }
  }, []);

  return (
    <>
      <KeyFigures summary={summary} />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Panel
          title={`Roads of ${summary.city}`}
          aside={<ColoringSwitch value={coloring} onChange={setColoring} />}
        >
          <div className="border-b border-line px-4 py-2">
            <RoadSearch selected={road} onSelect={selectRoad} />
          </div>
          <div className="flex h-[26rem] flex-col lg:h-auto lg:min-h-[40rem] lg:flex-1">
            <NetworkMap
              summary={summary}
              groups={groups}
              coloring={coloring}
              segmentId={segmentId}
              road={road}
              junctions={
                junctions.status === "success" ? junctions.data.junctions : NO_JUNCTIONS
              }
              junctionId={junctionId}
              onSelectSegment={setSegmentId}
              onSelectJunction={setJunctionId}
            />
          </div>
          <MapLegend coloring={coloring} groups={groups} onGroupsChange={setGroups} />
        </Panel>
        <div className="flex min-w-0 flex-col gap-4">
          <SegmentPanel result={segmentId === null ? null : segment} />
          <JunctionList
            result={junctions}
            centre={summary.centre}
            selected={junctionId} onSelect={setJunctionId} />
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">
        <ClassLengths summary={summary} />
        <ValueSources summary={summary} />
        <Exclusions summary={summary} />
      </div>
    </>
  );
}

function SourceNote({ summary }: { summary: NetworkSummary }) {
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        Roads: <ExternalLink href={summary.source.url}>© OpenStreetMap contributors</ExternalLink>,
        available under the{" "}
        <ExternalLink href={summary.source.licence_url}>Open Database Licence</ExternalLink>,
        processed by CityFlow. Map:{" "}
        <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
        <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>.
      </p>
      <p>
        Two carriageways of one road count separately. Listed important junctions are at
        least {summary.importance_spacing_m} m apart. The page shows no traffic.
      </p>
    </footer>
  );
}

function Content({ result }: { result: QueryResult<NetworkSummary> }) {
  if (result.status === "loading") {
    return (
      <Loading label="Loading road network…">
        <Skeleton className="h-24" />
        <Skeleton className="mt-4 h-[40rem]" />
      </Loading>
    );
  }
  if (result.status === "error") {
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Road network unavailable"
          description={
            result.error instanceof ApiError
              ? `${result.error.message}.`
              : "The road network could not be loaded."
          }
          retryLabel="Reload road network"
          onRetry={result.retry}
        />
      </div>
    );
  }
  return (
    <>
      <Explorer summary={result.data} />
      <SourceNote summary={result.data} />
    </>
  );
}

export function NetworkPage() {
  const result = useQuery("summary", getSummary);
  const timeZone = useTimeZone();
  const summary = result.status === "success" ? result.data : null;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-[22px] leading-8 font-semibold">Road Network</h1>
        <p className="mt-1 text-ink-muted">
          {summary
            ? `Roads for motor vehicles within ${formatNumber(summary.radius_km)} km of the centre of ${summary.city}. OpenStreetMap data from ${formatLongDate(summary.data_date, timeZone)}.`
            : "Roads for motor vehicles from OpenStreetMap."}
        </p>
      </div>
      <Content result={result} />
    </div>
  );
}
