"use client";

import type { Map as MapLibreMap } from "maplibre-gl";
import { useCallback, useMemo } from "react";
import { BaseMap } from "@/components/base-map";
import type { City } from "@/lib/api";

const CITY_ZOOM = 12;
const CITY_LABEL_LAYERS = ["label_city", "label_city_capital"];

function createMarkerElement(): HTMLElement {
  const element = document.createElement("div");
  element.className = "size-3 rounded-full border-2 border-white bg-map-marker";
  return element;
}

export function CityMap({ city }: { city: City }) {
  const { name, latitude, longitude } = city;
  const view = useMemo(
    () => ({
      center: [longitude, latitude] as [number, number],
      zoom: CITY_ZOOM,
    }),
    [longitude, latitude],
  );
  const addMarker = useCallback(
    (map: MapLibreMap, maplibre: typeof import("maplibre-gl")) => {
      new maplibre.Marker({ element: createMarkerElement() })
        .setLngLat([longitude, latitude])
        .addTo(map);
      map.once("style.load", () => {
        // Moves city names above their centre, where the marker would cover them.
        for (const layer of CITY_LABEL_LAYERS) {
          if (map.getLayer(layer)) {
            map.setLayoutProperty(layer, "text-offset", [0, -1]);
          }
        }
      });
    },
    [longitude, latitude],
  );

  return (
    <BaseMap
      place={name}
      view={view}
      resetLabel="Reset to city"
      onCreate={addMarker}
    />
  );
}
