"use client";

import type {
  CircleLayerSpecification,
  ExpressionSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import { useEffect, useState } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { BaseMap, type MapView } from "@/components/base-map";
import { MapTooltip } from "@/components/map-tooltip";
import { analyticsRegion } from "@/config/region";
import {
  getRoadName,
  getStep,
  type Sensor,
} from "@/lib/analytics";
import { getLevelName, RATIO_STEPS } from "@/lib/congestion";
import { formatNumber, formatPercent } from "@/lib/format";
import { getFirstLabelLayer, resolveColor } from "@/lib/map";

const SOURCE = "sensors";
const LAYER = "sensors";
/** Half the width of the area around the pointer in which a sensor is found. */
const HIT_PX = 12;

// The area that holds every sensor of the dataset
const VIEW: MapView = {
  bounds: [
    [-122.08, 37.25],
    [-121.84, 37.43],
  ],
  padding: 32,
};

export type MapSensor = Pick<
  Sensor,
  | "sensor_id"
  | "freeway"
  | "direction"
  | "latitude"
  | "longitude"
  | "average_speed_kmh"
  | "speed_ratio"
>;

const toFeatures = (sensors: MapSensor[]) => ({
  type: "FeatureCollection" as const,
  features: sensors.map((sensor) => ({
    type: "Feature" as const,
    geometry: {
      type: "Point" as const,
      coordinates: [sensor.longitude, sensor.latitude],
    },
    properties: {
      id: sensor.sensor_id,
      color: resolveColor(
        sensor.speed_ratio === null
          ? "var(--color-white)"
          : getStep(RATIO_STEPS, sensor.speed_ratio).color,
      ),
      border: resolveColor(
        sensor.speed_ratio === null ? "var(--color-ink-muted)" : "var(--color-white)",
      ),
      // Slower sensors are drawn above faster ones, and those without data below.
      order: sensor.speed_ratio === null ? -2 : -sensor.speed_ratio,
    },
  })),
});

const whenSelected = (
  sensorId: string | null,
  selected: number | string,
  other: number | ExpressionSpecification,
): ExpressionSpecification => [
  "case",
  ["==", ["get", "id"], sensorId ?? ""],
  selected,
  other,
];

interface SensorLayerProps {
  map: MapLibreMap;
  sensors: MapSensor[];
  selected: string | null;
  onSelect: (sensorId: string) => void;
  /** Names the speed in the tooltip. */
  speedLabel?: string;
}

function SensorLayer({
  map,
  sensors,
  selected,
  onSelect,
  speedLabel = "average speed",
}: SensorLayerProps) {
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(
    null,
  );

  useEffect(() => {
    const data = toFeatures(sensors);
    const source = map.getSource<GeoJSONSource>(SOURCE);
    if (source) {
      source.setData(data);
      return;
    }
    map.addSource(SOURCE, { type: "geojson", data });
    const layer: CircleLayerSpecification = {
      id: LAYER,
      type: "circle",
      source: SOURCE,
      layout: { "circle-sort-key": ["get", "order"] },
      paint: { "circle-color": ["get", "color"] },
    };
    map.addLayer(layer, getFirstLabelLayer(map));
  }, [map, sensors]);

  useEffect(() => {
    map.setPaintProperty(LAYER, "circle-radius", [
      "interpolate",
      ["linear"],
      ["zoom"],
      9,
      whenSelected(selected, 7, 4),
      14,
      whenSelected(selected, 12, 9),
    ]);
    map.setPaintProperty(LAYER, "circle-stroke-width", whenSelected(selected, 3, 1));
    map.setPaintProperty(
      LAYER,
      "circle-stroke-color",
      whenSelected(selected, resolveColor("var(--color-brand)"), ["get", "border"]),
    );
  }, [map, selected]);

  useEffect(() => {
    /** The sensor closest to the pointer, as sensors are small and overlap. */
    function find({ point }: MapMouseEvent) {
      const distance = (feature: { geometry: unknown }) => {
        const { coordinates } = feature.geometry as { coordinates: [number, number] };
        const position = map.project(coordinates);
        return Math.hypot(position.x - point.x, position.y - point.y);
      };
      const nearby = map.queryRenderedFeatures(
        [
          [point.x - HIT_PX, point.y - HIT_PX],
          [point.x + HIT_PX, point.y + HIT_PX],
        ],
        { layers: [LAYER] },
      );
      const [nearest] = nearby.sort((a, b) => distance(a) - distance(b));
      return nearest ? String(nearest.properties.id) : null;
    }
    function handleMove(event: MapMouseEvent) {
      const id = find(event);
      map.getCanvas().style.cursor = id ? "pointer" : "";
      setHover(id ? { id, x: event.point.x, y: event.point.y } : null);
    }
    function handleClick(event: MapMouseEvent) {
      const id = find(event);
      if (id) onSelect(id);
    }
    const clear = () => setHover(null);

    map.on("mousemove", handleMove);
    map.on("mouseout", clear);
    map.on("click", handleClick);
    return () => {
      map.off("mousemove", handleMove);
      map.off("mouseout", clear);
      map.off("click", handleClick);
    };
  }, [map, onSelect]);

  const sensor = hover && sensors.find(({ sensor_id }) => sensor_id === hover.id);
  if (!hover || !sensor) return null;
  return (
    <MapTooltip map={map} x={hover.x} y={hover.y}>
      <ChartTooltip
        title={`Sensor ${sensor.sensor_id}, ${getRoadName(sensor)}`}
        rows={
          sensor.speed_ratio === null || sensor.average_speed_kmh === null
            ? [{ label: "", value: "Too little data" }]
            : [
                {
                  label: `of free-flow speed, ${getLevelName(sensor.speed_ratio).toLowerCase()}`,
                  value: formatPercent(sensor.speed_ratio),
                },
                {
                  label: speedLabel,
                  value: `${formatNumber(sensor.average_speed_kmh)} km/h`,
                },
              ]
        }
      />
    </MapTooltip>
  );
}

export function SensorMap(props: Omit<SensorLayerProps, "map">) {
  return (
    <BaseMap place={analyticsRegion.name} view={VIEW} resetLabel="Reset map">
      {(map) => <SensorLayer map={map} {...props} />}
    </BaseMap>
  );
}
