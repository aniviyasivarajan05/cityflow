"use client";

import type {
  ExpressionSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { BaseMap, type MapView } from "@/components/base-map";
import { MapTooltip } from "@/components/map-tooltip";
import {
  KINDS,
  SEVERITIES,
  type AlertDetails,
  type AlertPoint,
  type Severity,
  type Source,
} from "@/lib/alerts";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";

const PLACES = "alert-places";
const SITES = "alert-sites";
const HIT_PX = 10;
const RADIUS: Record<Severity, number> = { low: 4, medium: 6, high: 8.5 };
const RANK: Severity[] = ["low", "medium", "high"];

const VIEWS: Record<Source, { place: string; view: MapView }> = {
  historical_replay: {
    place: "San Francisco Bay Area",
    view: {
      bounds: [
        [-122.08, 37.25],
        [-121.84, 37.43],
      ],
      padding: 32,
    },
  },
  simulated: {
    place: "central Thrissur",
    view: {
      bounds: [
        [76.2, 10.51],
        [76.229, 10.539],
      ],
      padding: 8,
    },
  },
};

export interface AlertPlace {
  key: string;
  latitude: number;
  longitude: number;
  severity: Severity;
  /** All alerts here are about sensors without usable data. */
  fault: boolean;
  /** In the order of the API, latest first. */
  alerts: AlertPoint[];
}

const isFault = ({ kind }: AlertPoint) => kind === "missing_data" || kind === "stuck_sensor";

/** One mark for each place, because a sensor can have many alerts. */
export function groupByPlace(points: AlertPoint[]): AlertPlace[] {
  const places = new Map<string, AlertPlace>();
  for (const point of points) {
    const key = `${point.longitude},${point.latitude}`;
    const known = places.get(key);
    if (!known) {
      const { latitude, longitude, severity } = point;
      const fault = isFault(point);
      places.set(key, { key, latitude, longitude, severity, fault, alerts: [point] });
      continue;
    }
    known.alerts.push(point);
    known.fault &&= isFault(point);
    if (RANK.indexOf(point.severity) > RANK.indexOf(known.severity)) {
      known.severity = point.severity;
    }
  }
  return [...places.values()];
}

/** The alert after the selected one at this place, so that repeated clicks show them all. */
export function getNextAlert({ alerts }: AlertPlace, selected: string | null): AlertPoint {
  const index = alerts.findIndex(({ id }) => id === selected);
  return alerts[(index + 1) % alerts.length];
}

const toPlaceFeatures = (places: AlertPlace[]) => ({
  type: "FeatureCollection" as const,
  features: places.map(({ key, latitude, longitude, severity, fault }) => ({
    type: "Feature" as const,
    geometry: { type: "Point" as const, coordinates: [longitude, latitude] },
    properties: { key, fault, radius: RADIUS[severity] },
  })),
});

const toPoint = (longitude: number, latitude: number) => ({
  type: "Point" as const,
  coordinates: [longitude, latitude],
});

function toSiteFeatures(details: AlertDetails | null) {
  type Shape = NonNullable<AlertDetails["sites"][number]["geometry"]> | ReturnType<typeof toPoint>;
  const shapes = (details?.sites ?? []).flatMap<Shape>(({ geometry, latitude, longitude }) => {
    if (geometry) return [geometry];
    return longitude !== null && latitude !== null ? [toPoint(longitude, latitude)] : [];
  });
  // Many roads are shorter than the mark that lies on them, so a ring shows the place as well.
  if (details && shapes.some(({ type }) => type !== "Point")) {
    shapes.push(toPoint(details.longitude, details.latitude));
  }
  return {
    type: "FeatureCollection" as const,
    features: shapes.map((geometry) => ({ type: "Feature" as const, geometry, properties: {} })),
  };
}

/** Marks grow with the zoom level. */
const scaleRadius = (radius: number | ExpressionSpecification): ExpressionSpecification => [
  "interpolate",
  ["linear"],
  ["zoom"],
  9,
  ["*", 0.7, radius],
  14,
  ["*", 1.4, radius],
];

function addLayers(map: MapLibreMap) {
  const labels = getFirstLabelLayer(map);
  const empty = { type: "FeatureCollection" as const, features: [] };
  const brand = resolveColor("var(--color-brand)");
  map.addSource(SITES, { type: "geojson", data: empty });
  map.addSource(PLACES, { type: "geojson", data: empty });
  map.addLayer(
    {
      id: "alert-roads",
      type: "line",
      source: SITES,
      filter: ["==", ["geometry-type"], "LineString"],
      layout: { "line-cap": "round" },
      paint: { "line-color": brand, "line-width": 7, "line-opacity": 0.7 },
    },
    labels,
  );
  map.addLayer(
    {
      id: PLACES,
      type: "circle",
      source: PLACES,
      layout: { "circle-sort-key": ["get", "radius"] },
      paint: {
        "circle-radius": scaleRadius(["get", "radius"]),
        // Hollow for sensor faults and filled for traffic
        "circle-color": [
          "case",
          ["get", "fault"],
          resolveColor("var(--color-white)"),
          resolveColor("var(--color-scale-4)"),
        ],
        "circle-stroke-width": ["case", ["get", "fault"], 2, 1],
        "circle-stroke-color": [
          "case",
          ["get", "fault"],
          resolveColor("var(--color-scale-4)"),
          resolveColor("var(--color-white)"),
        ],
      },
    },
    labels,
  );
  map.addLayer(
    {
      id: "alert-selection",
      type: "circle",
      source: SITES,
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": scaleRadius(11),
        "circle-color": "transparent",
        "circle-stroke-width": 3,
        "circle-stroke-color": brand,
      },
    },
    labels,
  );
}

interface LayersProps {
  map: MapLibreMap;
  points: AlertPoint[];
  /** Null until the details of the selected alert have loaded. */
  details: AlertDetails | null;
  selected: string | null;
  onSelect: (id: string) => void;
}

function AlertLayers({ map, points, details, selected, onSelect }: LayersProps) {
  const [hover, setHover] = useState<{ key: string; x: number; y: number } | null>(null);
  const places = useMemo(() => groupByPlace(points), [points]);
  // Read by the click handler, which then need not be replaced with every selection.
  const latest = useRef({ places, selected, onSelect });
  useEffect(() => {
    latest.current = { places, selected, onSelect };
  });

  // Runs before the effects below, which change these layers.
  useEffect(() => {
    if (!map.getSource(PLACES)) addLayers(map);
  }, [map]);

  useEffect(() => {
    map.getSource<GeoJSONSource>(PLACES)?.setData(toPlaceFeatures(places));
  }, [map, places]);

  useEffect(() => {
    map.getSource<GeoJSONSource>(SITES)?.setData(toSiteFeatures(details));
    // Selecting an alert in the list can leave it outside the visible part.
    if (details) {
      const centre: [number, number] = [details.longitude, details.latitude];
      if (!map.getBounds().contains(centre)) map.easeTo({ center: centre });
    }
  }, [map, details]);

  useEffect(() => {
    /** The place closest to the pointer, as marks can overlap. */
    function find({ point }: MapMouseEvent): AlertPlace | undefined {
      const keys = map
        .queryRenderedFeatures(
          [
            [point.x - HIT_PX, point.y - HIT_PX],
            [point.x + HIT_PX, point.y + HIT_PX],
          ],
          { layers: [PLACES] },
        )
        .map(({ properties }) => properties.key);
      const distance = ({ longitude, latitude }: AlertPlace) => {
        const position = map.project([longitude, latitude]);
        return Math.hypot(position.x - point.x, position.y - point.y);
      };
      return latest.current.places
        .filter(({ key }) => keys.includes(key))
        .toSorted((a, b) => distance(a) - distance(b))[0];
    }
    function handleMove(event: MapMouseEvent) {
      const place = find(event);
      map.getCanvas().style.cursor = place ? "pointer" : "";
      setHover(place ? { key: place.key, x: event.point.x, y: event.point.y } : null);
    }
    function handleClick(event: MapMouseEvent) {
      const place = find(event);
      if (place) latest.current.onSelect(getNextAlert(place, latest.current.selected).id);
    }
    const clear = () => setHover(null);

    map.on("mousemove", handleMove);
    map.on("mouseout", clear);
    // The place moves away from below the pointer.
    map.on("movestart", clear);
    map.on("click", handleClick);
    return () => {
      map.off("mousemove", handleMove);
      map.off("mouseout", clear);
      map.off("movestart", clear);
      map.off("click", handleClick);
    };
  }, [map]);

  const place = hover && places.find(({ key }) => key === hover.key);
  if (!hover || !place) return null;
  const { alerts } = place;
  return (
    <MapTooltip map={map} x={hover.x} y={hover.y}>
      <ChartTooltip
        title={alerts[0].place.replace(/ and \d+ more .*$/, "")}
        rows={
          alerts.length === 1
            ? [
                { label: "", value: KINDS[alerts[0].kind] },
                { label: "severity", value: SEVERITIES[place.severity] },
              ]
            : [
                { label: "alerts start here", value: String(alerts.length) },
                { label: "highest severity", value: SEVERITIES[place.severity] },
              ]
        }
      />
    </MapTooltip>
  );
}

export function AlertMap({ source, ...props }: Omit<LayersProps, "map"> & { source: Source }) {
  const { place, view } = VIEWS[source];
  return (
    // A new map for each area
    <BaseMap key={source} place={place} view={view} resetLabel="Show the whole area">
      {(map) => <AlertLayers map={map} {...props} />}
    </BaseMap>
  );
}

export function AlertLegend({ simulated }: { simulated: boolean }) {
  const mark = (radius: number, className: string) => (
    <svg aria-hidden="true" width="20" height="20">
      <circle cx="10" cy="10" r={radius} strokeWidth="2" className={className} />
    </svg>
  );
  const filled = "fill-scale-4 stroke-none";
  return (
    <ul aria-label="Legend" className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      {(["low", "medium", "high"] as const).map((severity) => (
        <li key={severity} className="flex items-center gap-1">
          {mark(RADIUS[severity], filled)}
          {SEVERITIES[severity]} severity
        </li>
      ))}
      {!simulated && (
        <li className="flex items-center gap-1">
          {mark(6, "fill-white stroke-scale-4")}
          Hollow: only sensor faults
        </li>
      )}
      <li className="flex items-center gap-1">
        {mark(8, "fill-none stroke-brand")}
        {simulated ? "Selected alert, with its roads" : "Sensors of the selected alert"}
      </li>
    </ul>
  );
}
