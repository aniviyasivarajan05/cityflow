import type { ReactNode } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { ExternalLink } from "@/components/external-link";
import { SourceTag } from "@/components/network/source-tag";
import { Panel } from "@/components/panel";
import { formatNumber } from "@/lib/format";
import {
  describeEnd,
  getClassLabel,
  type SegmentDetails,
  type Sourced,
} from "@/lib/network";
import type { QueryResult } from "@/lib/use-query";

interface RowProps {
  label: string;
  /** Omitted for values that are neither mapped nor assumed. */
  source?: Sourced<unknown>["source"];
  children: ReactNode;
}

function Row({ label, source, children }: RowProps) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-t border-line px-4 py-1.5">
      <dt className="shrink-0 text-ink-muted">{label}</dt>
      <dd className="flex items-baseline gap-2 text-right">
        <span className={source === "assumed" ? "text-ink-muted italic" : "font-semibold"}>
          {children}
        </span>
        {source && <SourceTag source={source} />}
      </dd>
    </div>
  );
}

const formatLength = (metres: number) =>
  metres < 1000 ? `${Math.round(metres)} m` : `${formatNumber(metres / 1000)} km`;

function Details({ segment }: { segment: SegmentDetails }) {
  const { oneway, lanes, mapped_lanes, speed_kmh, bridge, start, end } = segment;
  return (
    <>
      <div className="px-4 py-3">
        <p className="font-semibold">{segment.name ?? "Unnamed road"}</p>
        <p className="text-xs text-ink-muted">
          {getClassLabel(segment.road_class)}
          {segment.ref && `, ${segment.ref}`}
          {!segment.name && ", no name mapped"}
        </p>
      </div>
      <dl>
        <Row label="Direction" source={oneway.source}>
          {oneway.value ? "One-way" : "Two-way"}
        </Row>
        <Row label={oneway.value ? "Lanes" : "Lanes, both directions"} source={lanes.source}>
          {lanes.value}
        </Row>
        {mapped_lanes !== null && (
          <div className="px-4 pb-2 text-xs text-ink-muted">
            <dt className="sr-only">Reason for the correction</dt>
            <dd>
              OpenStreetMap has {mapped_lanes} lanes here, which count both directions of the
              road. The other direction is a road of its own on the map.
            </dd>
          </div>
        )}
        <Row
          label={speed_kmh.source === "mapped" ? "Speed limit" : "Speed, not a legal limit"}
          source={speed_kmh.source}
        >
          {formatNumber(speed_kmh.value)} km/h
        </Row>
        <Row label="Bridge" source={bridge.source}>
          {bridge.value ? "Yes" : "No"}
        </Row>
        {segment.tunnel && <Row label="Tunnel or underpass">Yes</Row>}
        {segment.roundabout && <Row label="Roundabout">Yes</Row>}
        <Row label="Length">{formatLength(segment.length_m)}</Row>
        <Row label="Free-flow time">
          {formatNumber(segment.free_flow_seconds)} s
        </Row>
        <Row label={oneway.value ? "From" : "One end"}>{describeEnd(start)}</Row>
        <Row label={oneway.value ? "To" : "Other end"}>{describeEnd(end)}</Row>
        <Row label="Routing network">{segment.routable ? "Included" : "Excluded"}</Row>
      </dl>
      <p className="border-t border-line px-4 py-2 text-xs">
        <ExternalLink href={segment.osm_url}>View in OpenStreetMap</ExternalLink>
      </p>
    </>
  );
}

interface SegmentPanelProps {
  /** Null until a road is selected. */
  result: QueryResult<SegmentDetails> | null;
}

export function SegmentPanel({ result }: SegmentPanelProps) {
  return (
    <Panel title="Road segment">
      {result ? (
        <QueryContent
          result={result}
          subject="road segment"
          skeletonClass="m-4 min-h-72 flex-1"
        >
          {(segment) => <Details segment={segment} />}
        </QueryContent>
      ) : (
        <p className="p-4 text-ink-muted">
          Select a road on the map or search for its name to see direction, lanes, speed
          and connections.
        </p>
      )}
    </Panel>
  );
}
