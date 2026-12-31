"use client";

import type {
  ErrorEvent,
  ExpressionSpecification,
  FilterSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { BaseMap, type MapView } from "@/components/base-map";
import { MapTooltip } from "@/components/map-tooltip";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";
import {
  getAreaBounds,
  getClassLabel,
  getTileUrl,
  ROAD_GROUPS,
  type ImportantJunction,
  type NetworkSummary,
  type Road,
  type RoadGroup,
} from "@/lib/network";

const ROADS = "roads";
const JUNCTIONS = "junctions";
const ARROW = "one-way-arrow";
/** Half the width of the area around the pointer in which a road is found. */
const HIT_PX = 5;
const JUNCTION_ZOOM = 15;
const NARROW_ROADS = 1;
/** Tiles contain local and service roads from this zoom level. */
const SMALL_ROADS_ZOOM = 12;

export type Coloring = "class" | "speed" | "routing";

/** Views with two kinds of roads, which also differ by a dashed line. */
export const TWO_KINDS = {
  speed: {
    solid: { label: "Speed limit mapped", color: "var(--color-road-primary)" },
    dashed: { label: "Speed assumed", color: "var(--color-road-local)" },
    isSolid: ["!", ["get", "speed_assumed"]] as ExpressionSpecification,
  },
  routing: {
    solid: { label: "Routing network", color: "var(--color-road-local)" },
    dashed: { label: "Excluded from routing", color: "var(--color-road-trunk)" },
    isSolid: ["get", "routable"] as ExpressionSpecification,
  },
};

/** Gives every road the value of its group. */
function matchGroup(
  getValue: (group: (typeof ROAD_GROUPS)[number], index: number) => number | string,
  otherwise: number | string,
) {
  const cases = ROAD_GROUPS.flatMap((group, index) => [group.key, getValue(group, index)]);
  // The type of MapLibre cannot describe a list of variable length.
  return ["match", ["get", "road_group"], ...cases, otherwise] as unknown as
    ExpressionSpecification;
}

const NOTHING: FilterSpecification = ["boolean", false];
const ROAD_LAYERS = ["road-solid", "road-dashed"];

/** Lines widen with the zoom level. `extra` widens highlighted roads. */
function getWidth(extra = 0): ExpressionSpecification {
  const scale = (factor: number, least: number): ExpressionSpecification => [
    "+",
    extra,
    ["max", least, ["*", factor, matchGroup(({ width }) => width, NARROW_ROADS)]],
  ];
  return [
    "interpolate",
    ["exponential", 1.5],
    ["zoom"],
    11,
    scale(0.8, 0.3),
    12,
    scale(1, 0.5),
    16,
    scale(3, 3),
  ];
}

/** Drawn here because the map style has no arrow. Points along the line. */
function createArrow(): ImageData {
  const size = 24;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const context = canvas.getContext("2d")!;
  context.lineJoin = context.lineCap = "round";
  for (const [color, width] of [
    ["var(--color-white)", 7],
    ["var(--color-ink)", 3],
  ] as const) {
    context.strokeStyle = resolveColor(color);
    context.lineWidth = width;
    context.beginPath();
    context.moveTo(8, 5);
    context.lineTo(16, 12);
    context.lineTo(8, 19);
    context.stroke();
  }
  return context.getImageData(0, 0, size, size);
}

function addLayers(map: MapLibreMap, version: string) {
  const labels = getFirstLabelLayer(map);
  const line = { type: "line" as const, source: ROADS, "source-layer": ROADS };
  const round = { "line-cap": "round", "line-join": "round" } as const;
  const highlight = resolveColor("var(--color-brand)");
  map.addSource(ROADS, {
    type: "vector",
    tiles: [getTileUrl(version)],
    minzoom: 8,
    maxzoom: 15,
  });
  map.addLayer(
    {
      ...line,
      id: "road-highlight",
      filter: NOTHING,
      layout: round,
      paint: { "line-color": highlight, "line-width": getWidth(5), "line-opacity": 0.55 },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "road-solid",
      layout: {
        ...round,
        // Main roads are drawn above the smaller roads they cross.
        "line-sort-key": matchGroup((_, index) => -index, -ROAD_GROUPS.length),
      },
      paint: { "line-width": getWidth() },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "road-dashed",
      layout: { "line-join": "round" },
      paint: { "line-width": getWidth(0.4), "line-dasharray": [2, 1.5] },
    },
    labels,
  );
  map.addLayer(
    {
      ...line,
      id: "segment-selected",
      filter: NOTHING,
      layout: round,
      paint: { "line-color": highlight, "line-width": getWidth(3) },
    },
    labels,
  );
  if (!map.hasImage(ARROW)) map.addImage(ARROW, createArrow(), { pixelRatio: 2 });
  map.addLayer(
    {
      id: "road-arrows",
      type: "symbol",
      source: ROADS,
      "source-layer": ROADS,
      minzoom: 14,
      layout: {
        "symbol-placement": "line",
        "symbol-spacing": 90,
        "icon-image": ARROW,
        "icon-allow-overlap": true,
      },
    },
    labels,
  );
  map.addSource(JUNCTIONS, {
    type: "geojson",
    data: { type: "FeatureCollection", features: [] },
  });
  map.addLayer({
    id: "junction-circles",
    type: "circle",
    source: JUNCTIONS,
    paint: {
      "circle-radius": ["case", ["get", "selected"], 14, 10],
      "circle-color": [
        "case",
        ["get", "selected"],
        highlight,
        resolveColor("var(--color-ink)"),
      ],
      "circle-stroke-width": 2,
      "circle-stroke-color": resolveColor("var(--color-white)"),
    },
  });
  map.addLayer({
    id: "junction-ranks",
    type: "symbol",
    source: JUNCTIONS,
    layout: {
      "text-field": ["to-string", ["get", "rank"]],
      "text-font": ["Noto Sans Bold"],
      "text-size": 12,
      "text-allow-overlap": true,
    },
    paint: { "text-color": resolveColor("var(--color-white)") },
  });
}

interface NetworkLayersProps {
  map: MapLibreMap;
  version: string;
  groups: RoadGroup[];
  coloring: Coloring;
  segmentId: number | null;
  road: Road | null;
  junctions: ImportantJunction[];
  junctionId: number | null;
  onSelectSegment: (id: number) => void;
  onSelectJunction: (id: number) => void;
}

type TileNumber = { x: number; y: number; z: number };

/** Properties that MapLibre adds to the errors of a source. */
type TileError = ErrorEvent & {
  sourceId?: string;
  tile?: { tileID: { canonical: TileNumber } };
};

interface Hover {
  x: number;
  y: number;
  title: string;
  detail: string;
}

function NetworkLayers({
  map,
  version,
  groups,
  coloring,
  segmentId,
  road,
  junctions,
  junctionId,
  onSelectSegment,
  onSelectJunction,
}: NetworkLayersProps) {
  const [hover, setHover] = useState<Hover | null>(null);
  const [failedTiles, setFailedTiles] = useState<TileNumber[]>([]);
  const incomplete = failedTiles.length > 0;
  const [zoom, setZoom] = useState(() => map.getZoom());

  // Runs before the effects below, which change these layers.
  useEffect(() => {
    if (!map.getSource(ROADS)) addLayers(map, version);
    const handleError = (event: TileError) => {
      const number = event.tile?.tileID.canonical;
      if (event.sourceId === ROADS && number) {
        setFailedTiles((failed) => [...failed, number]);
      }
    };
    const handleZoom = () => setZoom(map.getZoom());
    map.on("error", handleError);
    map.on("zoomend", handleZoom);
    handleZoom();
    return () => {
      map.off("error", handleError);
      map.off("zoomend", handleZoom);
    };
  }, [map, version]);

  useEffect(() => {
    const shown: ExpressionSpecification = [
      "in",
      ["get", "road_group"],
      ["literal", groups],
    ];
    const kinds = coloring === "class" ? null : TWO_KINDS[coloring];
    map.setFilter("road-solid", kinds ? ["all", shown, kinds.isSolid] : shown);
    map.setFilter(
      "road-dashed",
      kinds ? ["all", shown, ["!", kinds.isSolid]] : NOTHING,
    );
    map.setFilter("road-arrows", ["all", shown, ["get", "oneway"]]);
    map.setPaintProperty(
      "road-solid",
      "line-color",
      kinds
        ? resolveColor(kinds.solid.color)
        : matchGroup(
            ({ color }) => resolveColor(color),
            resolveColor("var(--color-road-service)"),
          ),
    );
    if (kinds) {
      map.setPaintProperty("road-dashed", "line-color", resolveColor(kinds.dashed.color));
    }
  }, [map, groups, coloring]);

  useEffect(() => {
    map.setFilter(
      "segment-selected",
      segmentId === null ? NOTHING : ["==", ["get", "id"], segmentId],
    );
  }, [map, segmentId]);

  useEffect(() => {
    map.setFilter(
      "road-highlight",
      road ? ["==", ["get", "name"], road.name] : NOTHING,
    );
    if (!road) return;
    const { west, south, east, north } = road.bounds;
    map.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      { padding: 64, maxZoom: 16 },
    );
  }, [map, road]);

  useEffect(() => {
    map.getSource<GeoJSONSource>(JUNCTIONS)?.setData({
      type: "FeatureCollection",
      features: junctions.map(({ id, rank, longitude, latitude }) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [longitude, latitude] },
        properties: { id, rank, selected: id === junctionId },
      })),
    });
  }, [map, junctions, junctionId]);

  useEffect(() => {
    const junction = junctions.find(({ id }) => id === junctionId);
    if (junction) {
      map.easeTo({
        center: [junction.longitude, junction.latitude],
        zoom: Math.max(map.getZoom(), JUNCTION_ZOOM),
      });
    }
  }, [map, junctions, junctionId]);

  useEffect(() => {
    /** The topmost junction or road near the pointer. */
    function find({ point }: MapMouseEvent) {
      const [junction] = map.queryRenderedFeatures(point, {
        layers: ["junction-circles"],
      });
      if (junction) return junction;
      const [found] = map.queryRenderedFeatures(
        [
          [point.x - HIT_PX, point.y - HIT_PX],
          [point.x + HIT_PX, point.y + HIT_PX],
        ],
        { layers: ROAD_LAYERS },
      );
      return found;
    }
    function handleMove(event: MapMouseEvent) {
      const feature = find(event);
      map.getCanvas().style.cursor = feature ? "pointer" : "";
      if (!feature) {
        setHover(null);
        return;
      }
      const { rank, name, road_class } = feature.properties;
      setHover({
        x: event.point.x,
        y: event.point.y,
        title: rank ? "Important junction" : getClassLabel(road_class),
        detail: rank ? `Rank ${rank}` : (name ?? "Unnamed road"),
      });
    }
    function handleClick(event: MapMouseEvent) {
      const feature = find(event);
      if (!feature) return;
      const id = Number(feature.properties.id);
      if (feature.properties.rank) onSelectJunction(id);
      else onSelectSegment(id);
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
  }, [map, onSelectSegment, onSelectJunction]);

  const smallRoadsHidden =
    zoom < SMALL_ROADS_ZOOM && groups.some((key) => key === "local" || key === "service");
  return (
    <>
      {smallRoadsHidden && !incomplete && (
        <p className="absolute bottom-8 left-4 z-10 rounded-md border border-line bg-white px-3 py-2 text-xs">
          Zoom in to see local and service roads.
        </p>
      )}
      {incomplete && (
        <div
          role="alert"
          className="absolute bottom-8 left-4 z-10 rounded-md border border-line bg-white px-3 py-2 text-xs"
        >
          Some roads could not be loaded.{" "}
          <button
            type="button"
            onClick={() => {
              setFailedTiles([]);
              // MapLibre requests failed tiles again only if they are named.
              map.refreshTiles(ROADS, failedTiles);
            }}
            className="cursor-pointer font-medium underline underline-offset-2"
          >
            Try again
          </button>
        </div>
      )}
      {hover && (
        <MapTooltip map={map} x={hover.x} y={hover.y}>
          <ChartTooltip title={hover.title} rows={[{ label: "", value: hover.detail }]} />
        </MapTooltip>
      )}
    </>
  );
}

interface NetworkMapProps extends Omit<NetworkLayersProps, "map" | "version"> {
  summary: NetworkSummary;
}

export function NetworkMap({ summary, ...props }: NetworkMapProps) {
  const view = useMemo<MapView>(
    () => ({ bounds: getAreaBounds(summary), padding: 8 }),
    [summary],
  );
  return (
    <BaseMap place={summary.city} view={view} resetLabel="Show the whole network">
      {(map) => <NetworkLayers map={map} version={summary.version} {...props} />}
    </BaseMap>
  );
}
