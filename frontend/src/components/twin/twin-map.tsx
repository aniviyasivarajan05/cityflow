"use client";

import type {
  ExpressionSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { BaseMap, type MapView } from "@/components/base-map";
import { MapTooltip } from "@/components/map-tooltip";
import {
  CHANGE_COLORS,
  CHANGE_STEPS,
  formatChange,
  formatWhole,
  getRoadStyle,
  VOLUME_STEPS,
  type Closure,
  type SegmentChange,
  type TrafficView,
  type TwinRoad,
} from "@/lib/digital-twin";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";
import { getRoadLabel } from "@/lib/simulation";

export type TwinMapView = "edit" | TrafficView;

const SOURCE = "twin";
const HIT_PX = 6;
const CLOSED = "var(--color-ink)";
const LINES = ["twin-plain", "twin-fewer", "twin-solid"];

const scaleWidth = (width: ExpressionSpecification | number): ExpressionSpecification => [
  "interpolate",
  ["exponential", 1.5],
  ["zoom"],
  12,
  ["*", 0.7, width],
  17,
  ["*", 2.5, width],
];

function addLayers(map: MapLibreMap) {
  const labels = getFirstLabelLayer(map);
  const isKind = (...kinds: string[]): ExpressionSpecification => [
    "in",
    ["get", "kind"],
    ["literal", kinds],
  ];
  const line = { type: "line" as const, source: SOURCE };
  const paint = {
    "line-color": ["get", "color"] as ExpressionSpecification,
    "line-width": scaleWidth(["get", "width"]),
  };
  const round = { "line-cap": "round" as const, "line-join": "round" as const };
  map.addSource(SOURCE, {
    type: "geojson",
    data: { type: "FeatureCollection", features: [] },
  });
  map.addLayer(
    {
      ...line,
      id: "twin-highlight",
      filter: ["boolean", false],
      layout: round,
      paint: {
        "line-color": resolveColor("var(--color-warning)"),
        "line-width": scaleWidth(13),
        "line-opacity": 0.45,
      },
    },
    labels,
  );
  map.addLayer({ ...line, id: "twin-plain", filter: isKind("plain", "unclear", "none"), paint }, labels);
  // Roads with less traffic are dashed, so that colour is not the only sign.
  map.addLayer(
    {
      ...line,
      id: "twin-fewer",
      filter: isKind("fewer"),
      paint: { ...paint, "line-dasharray": [1.5, 0.8] },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "twin-solid",
      filter: isKind("volume", "more"),
      layout: { ...round, "line-sort-key": ["get", "width"] },
      paint,
    },
    labels,
  );
  // A dark line with white bars across it, like a barrier.
  map.addLayer(
    {
      ...line,
      id: "twin-closed",
      filter: ["boolean", false],
      paint: { "line-color": resolveColor(CLOSED), "line-width": scaleWidth(8) },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "twin-closed-bars",
      filter: ["boolean", false],
      paint: {
        "line-color": resolveColor("var(--color-white)"),
        "line-width": scaleWidth(5),
        "line-dasharray": [0.5, 0.7],
      },
    },
    labels,
  );
}

interface TwinLayersProps {
  map: MapLibreMap;
  roads: TwinRoad[];
  closures: Closure[];
  view: TwinMapView;
  segments: SegmentChange[];
  hours: number;
  highlighted: number | null;
  onPick: (id: number) => void;
}

interface Hover {
  x: number;
  y: number;
  id: number;
}

function describe(change: SegmentChange | undefined, view: TrafficView, hours: number) {
  if (!change) return { value: "No traffic", label: "in the simulation" };
  if (view !== "difference") {
    const vehicles = view === "before" ? change.vehicles_before : change.vehicles_after;
    return { value: formatWhole(vehicles / hours), label: "vehicles per hour" };
  }
  const difference = (change.vehicles_after - change.vehicles_before) / hours;
  return {
    value: formatChange(difference, formatWhole),
    label: change.vehicles_clear
      ? "vehicles per hour"
      : "vehicles per hour, within random variation",
  };
}

function TwinLayers(props: TwinLayersProps) {
  const { map, roads, closures, view, segments, hours, highlighted, onPick } = props;
  const [hover, setHover] = useState<Hover | null>(null);
  const changes = useMemo(() => new Map(segments.map((row) => [row.id, row])), [segments]);

  // Runs before the effects below, which change these layers.
  useEffect(() => {
    if (!map.getSource(SOURCE)) addLayers(map);
  }, [map]);

  useEffect(() => {
    map.getSource<GeoJSONSource>(SOURCE)?.setData({
      type: "FeatureCollection",
      features: roads.map(({ id, geometry }) => {
        const style =
          view === "edit"
            ? { kind: "plain", width: 2.5, color: "var(--color-road-local)" }
            : getRoadStyle(changes.get(id), view, hours);
        return {
          type: "Feature",
          geometry,
          properties: { id, ...style, color: resolveColor(style.color) },
        };
      }),
    });
  }, [map, roads, changes, view, hours]);

  useEffect(() => {
    // The traffic without the closure is shown without closed roads.
    const ids = view === "before" ? [] : closures.map(({ segment_id }) => segment_id);
    for (const layer of ["twin-closed", "twin-closed-bars"]) {
      map.setFilter(layer, ["in", ["get", "id"], ["literal", ids]]);
    }
  }, [map, closures, view]);

  useEffect(() => {
    map.setFilter(
      "twin-highlight",
      highlighted === null ? ["boolean", false] : ["==", ["get", "id"], highlighted],
    );
    const points = roads.find(({ id }) => id === highlighted)?.geometry.coordinates;
    const middle = points?.[Math.floor(points.length / 2)];
    // A road chosen in a list can lie outside the visible part.
    if (middle && !map.getBounds().contains(middle)) map.easeTo({ center: middle });
  }, [map, roads, highlighted]);

  useEffect(() => {
    const find = ({ point }: MapMouseEvent) =>
      map.queryRenderedFeatures(
        [
          [point.x - HIT_PX, point.y - HIT_PX],
          [point.x + HIT_PX, point.y + HIT_PX],
        ],
        { layers: ["twin-closed", ...LINES] },
      )[0];
    function handleMove(event: MapMouseEvent) {
      const feature = find(event);
      map.getCanvas().style.cursor = feature ? "pointer" : "";
      setHover(
        feature
          ? { x: event.point.x, y: event.point.y, id: Number(feature.properties.id) }
          : null,
      );
    }
    function handleClick(event: MapMouseEvent) {
      const feature = find(event);
      if (feature) onPick(Number(feature.properties.id));
    }
    const clear = () => setHover(null);

    map.on("mousemove", handleMove);
    map.on("mouseout", clear);
    // The road moves away from below the pointer.
    map.on("movestart", clear);
    map.on("click", handleClick);
    return () => {
      map.off("mousemove", handleMove);
      map.off("mouseout", clear);
      map.off("movestart", clear);
      map.off("click", handleClick);
    };
  }, [map, onPick]);

  const road = hover && roads.find(({ id }) => id === hover.id);
  if (!road) return null;
  const closed = closures.some(({ segment_id }) => segment_id === road.id);
  const row =
    view === "edit"
      ? { value: closed ? "Closed" : "Open", label: closed ? "click to open" : "click to close" }
      : describe(changes.get(road.id), view, hours);
  return (
    <MapTooltip map={map} x={hover.x} y={hover.y}>
      <ChartTooltip title={getRoadLabel(road)} rows={[row]} />
    </MapTooltip>
  );
}

/** Must keep every road of the study area visible. */
function getBounds(roads: TwinRoad[]): [[number, number], [number, number]] {
  const points = roads.flatMap(({ geometry }) => geometry.coordinates);
  const [x, y] = [points.map(([value]) => value), points.map(([, value]) => value)];
  return [
    [Math.min(...x), Math.min(...y)],
    [Math.max(...x), Math.max(...y)],
  ];
}

export function TwinMap(props: Omit<TwinLayersProps, "map">) {
  const { roads } = props;
  const view = useMemo<MapView>(() => ({ bounds: getBounds(roads), padding: 8 }), [roads]);
  return (
    <BaseMap place="central Thrissur" view={view} resetLabel="Show the whole study area">
      {(map) => <TwinLayers map={map} {...props} />}
    </BaseMap>
  );
}

function Swatch({ width, color, dash }: { width: number; color: string; dash?: string }) {
  return (
    <svg aria-hidden="true" width="22" height="10">
      <line x2="22" y1="5" y2="5" stroke={color} strokeWidth={width} strokeDasharray={dash} />
    </svg>
  );
}

function ClosedSwatch() {
  return (
    <svg aria-hidden="true" width="22" height="10">
      <line x2="22" y1="5" y2="5" stroke={CLOSED} strokeWidth="8" />
      <line x2="22" y1="5" y2="5" stroke="var(--color-white)" strokeWidth="5" strokeDasharray="3 4" />
    </svg>
  );
}

const TITLES: Record<TwinMapView, string> = {
  edit: "Roads",
  before: "Vehicles per hour without the closure",
  after: "Vehicles per hour with the closure",
  difference: "Change in vehicles per hour",
};

export function TwinLegend({ view }: { view: TwinMapView }) {
  const width = CHANGE_STEPS[1].width;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      <p className="font-medium">{TITLES[view]}</p>
      <ul aria-label={TITLES[view]} className="flex flex-wrap gap-x-4 gap-y-1">
        {(view === "before" || view === "after") &&
          VOLUME_STEPS.map((step) => (
            <li key={step.label} className="flex items-center gap-1.5">
              <Swatch width={step.width} color={step.color} />
              {step.label}
            </li>
          ))}
        {view === "difference" && (
          <>
            <li className="flex items-center gap-1.5">
              <Swatch width={width} color={CHANGE_COLORS.more} />
              More, solid line
            </li>
            <li className="flex items-center gap-1.5">
              <Swatch width={width} color={CHANGE_COLORS.fewer} dash="6 3" />
              Fewer, dashed line
            </li>
            <li className="flex items-center gap-1.5">
              <Swatch width={1.2} color={CHANGE_COLORS.unclear} />
              No clear change
            </li>
            <li>Wider lines mean larger changes</li>
          </>
        )}
        {view === "edit" && (
          <li className="flex items-center gap-1.5">
            <Swatch width={2.5} color="var(--color-road-local)" />
            Open
          </li>
        )}
        {view !== "before" && (
          <li className="flex items-center gap-1.5">
            <ClosedSwatch />
            Closed
          </li>
        )}
      </ul>
    </div>
  );
}
