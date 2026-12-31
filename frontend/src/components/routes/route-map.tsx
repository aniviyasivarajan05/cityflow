"use client";

import type {
  ExpressionSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import type { Feature, FeatureCollection } from "geojson";
import { useEffect, useMemo, useState } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { BaseMap, type MapView } from "@/components/base-map";
import { FailedTilesNote, useFailedTiles } from "@/components/failed-tiles";
import { MapTooltip } from "@/components/map-tooltip";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";
import { getAreaBounds, getTileUrl } from "@/lib/network";
import {
  getLineBounds,
  ROUTE_STYLES,
  type ClosedRoad,
  type Place,
  type Position,
  type RoutePlan,
  type RoutingInfo,
} from "@/lib/routes";

const ROADS = "roads";
const ROUTES = "routes";
const MARKS = "marks";
const HIT_PX = 6;
/** Tiles contain local and service roads from this zoom level. */
const SMALL_ROADS_ZOOM = 12;
const STEP_ZOOM = 16;

/** What a click on the map does. */
export type MapMode = "start" | "destination" | "close";

const collect = (features: Feature[]): FeatureCollection => ({
  type: "FeatureCollection",
  features,
});

const createPoint = (
  { latitude, longitude }: Position,
  properties: Record<string, unknown>,
): Feature => ({
  type: "Feature",
  geometry: { type: "Point", coordinates: [longitude, latitude] },
  properties,
});

function addLayers(map: MapLibreMap, version: string) {
  const labels = getFirstLabelLayer(map);
  const white = resolveColor("var(--color-white)");
  const ink = resolveColor("var(--color-ink)");
  const danger = resolveColor("var(--color-danger)");
  const round = { "line-cap": "round", "line-join": "round" } as const;
  const roads = { type: "line" as const, source: ROADS, "source-layer": ROADS };
  const width = (scale: number): ExpressionSpecification => [
    "interpolate",
    ["linear"],
    ["zoom"],
    11,
    scale,
    16,
    scale * 2,
  ];

  map.addSource(ROADS, {
    type: "vector",
    tiles: [getTileUrl(version)],
    minzoom: 8,
    maxzoom: 15,
  });
  map.addSource(ROUTES, { type: "geojson", data: collect([]) });
  map.addSource(MARKS, { type: "geojson", data: collect([]) });

  // Shows which roads can be closed. It is always there, so that they can be found.
  map.addLayer(
    {
      ...roads,
      id: "road-lines",
      paint: {
        "line-color": resolveColor("var(--color-road-local)"),
        "line-width": width(1),
      },
    },
    labels,
  );
  map.addLayer(
    {
      id: "route-original",
      type: "line",
      source: ROUTES,
      filter: ["==", ["get", "index"], -1],
      layout: { "line-join": "round" },
      paint: { "line-color": ink, "line-width": width(2), "line-dasharray": [1, 2] },
    },
    labels,
  );
  // Later routes are drawn first, and the selected route is drawn above all others.
  for (const selected of [false, true]) {
    for (const index of [2, 1, 0]) {
      const { color, dash } = ROUTE_STYLES[index];
      const id = `route-${index}${selected ? "-selected" : ""}`;
      const filter: ExpressionSpecification = [
        "all",
        ["==", ["get", "index"], index],
        ["==", ["get", "selected"], selected],
      ];
      map.addLayer(
        {
          id: `${id}-edge`,
          type: "line",
          source: ROUTES,
          filter,
          layout: round,
          paint: { "line-color": white, "line-width": width(selected ? 8 : 5) },
        },
        labels,
      );
      map.addLayer(
        {
          id,
          type: "line",
          source: ROUTES,
          filter,
          layout: dash ? { "line-join": "round" } : round,
          paint: {
            "line-color": resolveColor(color),
            "line-width": width(selected ? 5 : 3),
            ...(dash && { "line-dasharray": [...dash] }),
          },
        },
        labels,
      );
    }
  }
  map.addLayer(
    {
      ...roads,
      id: "road-closed",
      filter: ["boolean", false],
      paint: { "line-color": danger, "line-width": width(5), "line-dasharray": [0.6, 0.6] },
    },
    labels,
  );
  map.addLayer({
    id: "mark-circles",
    type: "circle",
    source: MARKS,
    paint: {
      "circle-radius": ["get", "radius"],
      "circle-color": ["get", "color"],
      "circle-stroke-width": 2,
      "circle-stroke-color": white,
    },
  });
  map.addLayer({
    id: "mark-letters",
    type: "symbol",
    source: MARKS,
    layout: {
      "text-field": ["get", "text"],
      "text-font": ["Noto Sans Bold"],
      "text-size": 12,
      "text-allow-overlap": true,
    },
    paint: { "text-color": white },
  });
}

/** A place on this route that is far from the other routes, for its number. */
function findOwnPlace(lines: [number, number][][], index: number): [number, number] {
  const others = lines.filter((_, other) => other !== index).flat();
  const line = lines[index];
  const inner = line.slice(Math.floor(line.length * 0.1), Math.ceil(line.length * 0.9));
  let best = line[Math.floor(line.length / 2)];
  if (others.length === 0) return best;
  let greatest = -1;
  for (const point of inner) {
    const distance = Math.min(
      ...others.map(([x, y]) => Math.hypot(x - point[0], y - point[1])),
    );
    if (distance > greatest) {
      greatest = distance;
      best = point;
    }
  }
  return best;
}

interface RouteLayersProps {
  map: MapLibreMap;
  version: string;
  mode: MapMode;
  start: Place | null;
  destination: Place | null;
  plan: RoutePlan | null;
  selected: number;
  closed: ClosedRoad[];
  /** A place to look at. A new object moves the map again. */
  focus: Position | null;
  onPick: (position: Position) => void;
  onCloseRoad: (road: ClosedRoad) => void;
}

interface Hover {
  x: number;
  y: number;
  name: string;
}

function RouteLayers({
  map,
  version,
  mode,
  start,
  destination,
  plan,
  selected,
  closed,
  focus,
  onPick,
  onCloseRoad,
}: RouteLayersProps) {
  const [hover, setHover] = useState<Hover | null>(null);
  const [zoom, setZoom] = useState(() => map.getZoom());
  const { incomplete, retry } = useFailedTiles(map, ROADS);

  // Runs before the effects below, which change these layers.
  useEffect(() => {
    if (!map.getSource(ROADS)) addLayers(map, version);
    const handleZoom = () => setZoom(map.getZoom());
    map.on("zoomend", handleZoom);
    return () => void map.off("zoomend", handleZoom);
  }, [map, version]);

  useEffect(() => {
    const lines = plan?.routes.map(({ geometry }, index) => ({
      type: "Feature" as const,
      geometry,
      properties: { index, selected: index === selected },
    }));
    const original = plan?.original && {
      type: "Feature" as const,
      geometry: plan.original.geometry,
      properties: { index: -1, selected: false },
    };
    map
      .getSource<GeoJSONSource>(ROUTES)
      ?.setData(collect([...(original ? [original] : []), ...(lines ?? [])]));
  }, [map, plan, selected]);

  useEffect(() => {
    const ink = resolveColor("var(--color-ink)");
    const lines = plan?.routes.map(({ geometry }) => geometry.coordinates) ?? [];
    const numbers =
      lines.length > 1
        ? lines.map((_, index) => {
            const [longitude, latitude] = findOwnPlace(lines, index);
            const color = resolveColor(ROUTE_STYLES[index].color);
            return createPoint(
              { latitude, longitude },
              { text: String(index + 1), radius: 9, color },
            );
          })
        : [];
    const gates =
      plan?.routes[selected]?.unclear_gates.map((gate) =>
        createPoint(gate, {
          text: "!",
          radius: 8,
          color: resolveColor("var(--color-warning)"),
        }),
      ) ?? [];
    const ends = [
      { place: start, text: "A" },
      { place: destination, text: "B" },
    ].flatMap(({ place, text }) =>
      place ? [createPoint(place, { text, radius: 12, color: ink })] : [],
    );
    map
      .getSource<GeoJSONSource>(MARKS)
      ?.setData(collect([...gates, ...numbers, ...ends]));
  }, [map, plan, selected, start, destination]);

  useEffect(() => {
    map.setFilter("road-closed", [
      "in",
      ["get", "id"],
      ["literal", closed.map(({ id }) => id)],
    ]);
  }, [map, closed]);

  // Shows new routes completely, but does not move the map when a road is closed.
  const trip = plan && [plan.start, plan.destination, plan.objective];
  const tripKey = trip && JSON.stringify(trip);
  useEffect(() => {
    if (!plan) return;
    const { west, south, east, north } = getLineBounds(
      plan.routes.map(({ geometry }) => geometry.coordinates),
    );
    map.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      { padding: 56, maxZoom: 16 },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- see above
  }, [map, tripKey]);

  useEffect(() => {
    // In the background, unless a road is about to be chosen.
    map.setPaintProperty("road-lines", "line-opacity", mode === "close" ? 1 : 0.3);
  }, [map, mode]);

  useEffect(() => {
    if (!focus) return;
    map.easeTo({
      center: [focus.longitude, focus.latitude],
      zoom: Math.max(map.getZoom(), STEP_ZOOM),
    });
  }, [map, focus]);

  useEffect(() => {
    const canvas = map.getCanvas();
    canvas.style.cursor = "crosshair";
    function findRoad({ point }: MapMouseEvent) {
      const [road] = map.queryRenderedFeatures(
        [
          [point.x - HIT_PX, point.y - HIT_PX],
          [point.x + HIT_PX, point.y + HIT_PX],
        ],
        { layers: ["road-lines"] },
      );
      return road;
    }
    function handleMove(event: MapMouseEvent) {
      const road = mode === "close" ? findRoad(event) : undefined;
      if (mode === "close") canvas.style.cursor = road ? "pointer" : "";
      setHover(
        road
          ? {
              x: event.point.x,
              y: event.point.y,
              name: road.properties.name ?? "Unnamed road",
            }
          : null,
      );
    }
    function handleClick(event: MapMouseEvent) {
      if (mode !== "close") {
        onPick({ latitude: event.lngLat.lat, longitude: event.lngLat.lng });
        return;
      }
      const road = findRoad(event);
      if (road) {
        onCloseRoad({
          id: Number(road.properties.id),
          name: road.properties.name ?? "Unnamed road",
        });
      }
    }
    const clear = () => setHover(null);
    map.on("mousemove", handleMove);
    map.on("mouseout", clear);
    map.on("movestart", clear);
    map.on("click", handleClick);
    return () => {
      map.off("mousemove", handleMove);
      map.off("mouseout", clear);
      map.off("movestart", clear);
      map.off("click", handleClick);
    };
  }, [map, mode, onPick, onCloseRoad]);

  return (
    <>
      {incomplete && <FailedTilesNote onRetry={retry} />}
      {!incomplete && mode === "close" && zoom < SMALL_ROADS_ZOOM && (
        <p className="absolute bottom-8 left-4 z-10 rounded-md border border-line bg-white px-3 py-2 text-xs">
          Zoom in to close local and service roads.
        </p>
      )}
      {hover && (
        <MapTooltip map={map} x={hover.x} y={hover.y}>
          <ChartTooltip title="Click to close" rows={[{ label: "", value: hover.name }]} />
        </MapTooltip>
      )}
    </>
  );
}

interface RouteMapProps extends Omit<RouteLayersProps, "map" | "version"> {
  info: RoutingInfo;
  /** Gives access to the centre of the map. */
  onReady: (map: MapLibreMap) => void;
}

export function RouteMap({ info, onReady, ...props }: RouteMapProps) {
  const view = useMemo<MapView>(
    () => ({ bounds: getAreaBounds(info), padding: 8 }),
    [info],
  );
  return (
    <BaseMap
      place={info.city}
      view={view}
      resetLabel="Show the whole area"
      onCreate={onReady}
    >
      {(map) => <RouteLayers map={map} version={info.version} {...props} />}
    </BaseMap>
  );
}
