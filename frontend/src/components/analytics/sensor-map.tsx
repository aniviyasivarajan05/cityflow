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
import { analyticsRegion } from "@/config/region";
import {
  getRoadName,
  getStep,
  SPEED_RATIO_STEPS,
  type Sensor,
} from "@/lib/analytics";
import { formatNumber, formatPercent } from "@/lib/format";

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

/** MapLibre cannot read CSS variables. */
function resolveColor(color: string): string {
  const name = /^var\((.+)\)$/.exec(color)?.[1];
  if (!name) return color;
  const styles = getComputedStyle(document.documentElement);
  return styles.getPropertyValue(name).trim() || "#000000";
}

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
          : getStep(SPEED_RATIO_STEPS, sensor.speed_ratio).color,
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
    // Below the labels, so place names stay readable
    const labels = map.getStyle().layers.find(({ type }) => type === "symbol");
    const layer: CircleLayerSpecification = {
      id: LAYER,
      type: "circle",
      source: SOURCE,
      layout: { "circle-sort-key": ["get", "order"] },
      paint: { "circle-color": ["get", "color"] },
    };
    map.addLayer(layer, labels?.id);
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
  const { clientWidth, clientHeight } = map.getContainer();
  return (
    <div
      className="pointer-events-none absolute z-10"
      style={{
        left: hover.x,
        top: hover.y,
        // Opens towards the centre, so the tooltip stays inside the map.
        transform: `translate(${hover.x > clientWidth / 2 ? "calc(-100% - 12px)" : "12px"}, ${hover.y > clientHeight / 2 ? "calc(-100% - 12px)" : "12px"})`,
      }}
    >
      <ChartTooltip
        title={`Sensor ${sensor.sensor_id}, ${getRoadName(sensor)}`}
        rows={
          sensor.speed_ratio === null || sensor.average_speed_kmh === null
            ? [{ label: "", value: "Too little data" }]
            : [
                {
                  label: "of free-flow speed",
                  value: formatPercent(sensor.speed_ratio),
                },
                {
                  label: speedLabel,
                  value: `${formatNumber(sensor.average_speed_kmh)} km/h`,
                },
              ]
        }
      />
    </div>
  );
}

export function SensorMap(props: Omit<SensorLayerProps, "map">) {
  return (
    <BaseMap place={analyticsRegion.name} view={VIEW} resetLabel="Reset map">
      {(map) => <SensorLayer map={map} {...props} />}
    </BaseMap>
  );
}
