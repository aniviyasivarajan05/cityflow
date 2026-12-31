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
import { getLevelName, RATIO_STEPS } from "@/lib/congestion";
import { formatDecimal, formatPercent } from "@/lib/format";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";
import { getAreaBounds } from "@/lib/network";
import {
  getRoadLabel,
  type SegmentState,
  type SimulatedRoad,
  type SimulationInfo,
} from "@/lib/simulation";

const TRAFFIC = "traffic";
const HIT_PX = 6;
const FEW = "var(--color-ink-muted)";
const LAYERS = ["traffic-speed", "traffic-few", "traffic-none"];

/** Lines widen with the zoom level. */
const scaleWidth = (width: number | ExpressionSpecification): ExpressionSpecification => [
  "interpolate",
  ["exponential", 1.5],
  ["zoom"],
  12,
  ["*", 0.7, width],
  17,
  ["*", 2.5, width],
];

/** Gives each road the value of its step. */
function matchStep(getValue: (step: (typeof RATIO_STEPS)[number]) => number | string) {
  const [first, ...others] = RATIO_STEPS;
  // The type of MapLibre cannot describe a list of variable length.
  return [
    "step",
    ["get", "ratio"],
    getValue(first),
    ...others.flatMap((step) => [step.from, getValue(step)]),
  ] as unknown as ExpressionSpecification;
}

function toFeatures(roads: SimulatedRoad[], states: Map<number, SegmentState>) {
  return {
    type: "FeatureCollection" as const,
    features: roads.map(({ id, geometry }) => {
      const state = states.get(id);
      return {
        type: "Feature" as const,
        geometry,
        properties: { id, status: state?.status ?? "none", ratio: state?.speed_ratio ?? 1 },
      };
    }),
  };
}

function addLayers(map: MapLibreMap) {
  const labels = getFirstLabelLayer(map);
  const line = { type: "line" as const, source: TRAFFIC };
  const hasStatus = (status: string): ExpressionSpecification => [
    "==",
    ["get", "status"],
    status,
  ];
  map.addSource(TRAFFIC, {
    type: "geojson",
    data: { type: "FeatureCollection", features: [] },
  });
  map.addLayer(
    {
      ...line,
      id: "traffic-selected",
      filter: ["boolean", false],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": resolveColor("var(--color-brand)"),
        "line-width": scaleWidth(12),
        "line-opacity": 0.6,
      },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "traffic-none",
      filter: hasStatus("none"),
      paint: {
        "line-color": resolveColor(FEW),
        "line-width": scaleWidth(2),
        "line-dasharray": [0.5, 2],
      },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "traffic-few",
      filter: hasStatus("few_vehicles"),
      paint: {
        "line-color": resolveColor(FEW),
        "line-width": scaleWidth(1.5),
        "line-dasharray": [3, 2],
      },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "traffic-speed",
      filter: hasStatus("speed"),
      layout: {
        "line-cap": "round",
        "line-join": "round",
        // Slow roads are drawn above the roads they cross.
        "line-sort-key": ["-", 0, ["get", "ratio"]],
      },
      paint: {
        "line-color": matchStep(({ color }) => resolveColor(color)),
        "line-width": scaleWidth(matchStep(({ width }) => width)),
      },
    },
    labels,
  );
}

interface TrafficLayersProps {
  map: MapLibreMap;
  roads: SimulatedRoad[];
  segments: SegmentState[];
  selected: number | null;
  onSelect: (id: number) => void;
}

interface Hover {
  x: number;
  y: number;
  id: number;
}

function describe(state: SegmentState | undefined): string {
  if (!state) return "No result";
  if (state.speed_kmh === null || state.speed_ratio === null) return "Too few vehicles";
  const ratio = formatPercent(state.speed_ratio);
  const level = getLevelName(state.speed_ratio).toLowerCase();
  return `${formatDecimal(state.speed_kmh)} km/h, ${ratio} of free flow, ${level}`;
}

function TrafficLayers({ map, roads, segments, selected, onSelect }: TrafficLayersProps) {
  const [hover, setHover] = useState<Hover | null>(null);
  const states = useMemo(
    () => new Map(segments.map((segment) => [segment.id, segment])),
    [segments],
  );

  // Runs before the effects below, which change these layers.
  useEffect(() => {
    if (!map.getSource(TRAFFIC)) addLayers(map);
  }, [map]);

  useEffect(() => {
    map.getSource<GeoJSONSource>(TRAFFIC)?.setData(toFeatures(roads, states));
  }, [map, roads, states]);

  useEffect(() => {
    map.setFilter(
      "traffic-selected",
      selected === null ? ["boolean", false] : ["==", ["get", "id"], selected],
    );
    const points = roads.find(({ id }) => id === selected)?.geometry.coordinates;
    // Selecting a road in a list can leave it outside the visible part.
    if (points && !map.getBounds().contains(points[Math.floor(points.length / 2)])) {
      map.easeTo({ center: points[Math.floor(points.length / 2)] });
    }
  }, [map, roads, selected]);

  useEffect(() => {
    const find = ({ point }: MapMouseEvent) =>
      map.queryRenderedFeatures(
        [
          [point.x - HIT_PX, point.y - HIT_PX],
          [point.x + HIT_PX, point.y + HIT_PX],
        ],
        { layers: LAYERS },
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
      if (feature) onSelect(Number(feature.properties.id));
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
  }, [map, onSelect]);

  const road = hover && roads.find(({ id }) => id === hover.id);
  return road ? (
    <MapTooltip map={map} x={hover.x} y={hover.y}>
      <ChartTooltip
        title={getRoadLabel(road)}
        rows={[{ label: "simulated", value: describe(states.get(road.id)) }]}
      />
    </MapTooltip>
  ) : null;
}

interface TrafficMapProps extends Omit<TrafficLayersProps, "map"> {
  area: SimulationInfo["area"];
}

export function TrafficMap({ area, ...props }: TrafficMapProps) {
  const view = useMemo<MapView>(
    () => ({
      bounds: getAreaBounds({ centre: area, radius_km: area.radius_m / 1000 }),
      padding: 8,
    }),
    [area],
  );
  return (
    <BaseMap place="central Thrissur" view={view} resetLabel="Show the whole study area">
      {(map) => <TrafficLayers map={map} {...props} />}
    </BaseMap>
  );
}

function Swatch({ width, color, dash }: { width: number; color: string; dash?: string }) {
  return (
    <svg aria-hidden="true" width="22" height="8">
      <line
        x2="22"
        y1="4"
        y2="4"
        stroke={color}
        strokeWidth={width}
        strokeDasharray={dash}
      />
    </svg>
  );
}

export function TrafficLegend({ fewVehicles }: { fewVehicles: number }) {
  const title = "Speed as a share of free flow";
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      <p className="font-medium">{title}</p>
      <ul aria-label={title} className="flex flex-wrap gap-x-4 gap-y-1">
        {RATIO_STEPS.map(({ label, color, width }) => (
          <li key={label} className="flex items-center gap-1.5">
            <Swatch width={width} color={color} />
            {label}
          </li>
        ))}
        <li className="flex items-center gap-1.5">
          <Swatch width={1.5} color={FEW} dash="5 3" />
          Too few vehicles (under {fewVehicles} in 15 minutes)
        </li>
        <li className="flex items-center gap-1.5">
          <Swatch width={2} color={FEW} dash="1 4" />
          No result
        </li>
      </ul>
    </div>
  );
}
