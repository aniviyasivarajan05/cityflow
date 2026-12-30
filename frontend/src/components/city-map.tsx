"use client";

import "maplibre-gl/dist/maplibre-gl.css";
import type { Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { MapControls } from "@/components/map-controls";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import type { City } from "@/lib/api";

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";
const LOAD_TIMEOUT_MS = 15_000;
const CITY_ZOOM = 12;
const CITY_LABEL_LAYERS = ["label_city", "label_city_capital"];

function createMarkerElement(): HTMLElement {
  const element = document.createElement("div");
  element.className = "size-3 rounded-full border-2 border-white bg-map-marker";
  return element;
}

export function CityMap({ city }: { city: City }) {
  const { name, latitude, longitude } = city;
  const frame = useRef<HTMLDivElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    let created: MapLibreMap | undefined;
    const fail = () => active && setFailed(true);
    const timer = setTimeout(fail, LOAD_TIMEOUT_MS);

    async function createMap() {
      // Loaded on demand because the library is large and needs a browser.
      const maplibre = await import("maplibre-gl");
      if (!active || !container.current) return;

      maplibre.setWorkerUrl(
        new URL(
          "maplibre-gl/dist/maplibre-gl-worker.mjs",
          import.meta.url,
        ).toString(),
      );
      const map = new maplibre.Map({
        container: container.current,
        style: STYLE_URL,
        center: [longitude, latitude],
        zoom: CITY_ZOOM,
        attributionControl: { compact: false },
        // Keeps page scrolling from being captured by the map.
        cooperativeGestures: true,
        locale: { "Map.Title": `Map of ${name}` },
      });
      created = map;
      map.addControl(new maplibre.ScaleControl(), "top-left");
      new maplibre.Marker({ element: createMarkerElement() })
        .setLngLat([longitude, latitude])
        .addTo(map);

      // A failed style is fatal, whereas a failed tile only leaves a gap.
      let styleLoaded = false;
      map.once("style.load", () => {
        styleLoaded = true;
        // Moves city names above their centre, where the marker would cover them.
        for (const layer of CITY_LABEL_LAYERS) {
          if (map.getLayer(layer)) {
            map.setLayoutProperty(layer, "text-offset", [0, -1]);
          }
        }
      });
      map.on("error", () => {
        if (!styleLoaded) fail();
      });
      // The "load" event waits for every tile, which hides a usable map on slow
      // connections, so the map is shown as soon as its first tile arrives.
      map.on("sourcedata", (event) => {
        if (!active || !event.tile) return;
        clearTimeout(timer);
        setFailed(false);
        setMap(map);
      });
    }

    createMap().catch(fail);

    return () => {
      active = false;
      clearTimeout(timer);
      setMap(null);
      created?.remove();
    };
  }, [name, latitude, longitude, attempt]);

  function reset() {
    map?.easeTo({
      center: [longitude, latitude],
      zoom: CITY_ZOOM,
      bearing: 0,
      pitch: 0,
    });
  }

  function retry() {
    setFailed(false);
    setAttempt((current) => current + 1);
  }

  return (
    <div ref={frame} className="relative flex-1 bg-white">
      {/* Positioned by a wrapper because MapLibre sets `position` on its container. */}
      <div className="absolute inset-0" inert={!map}>
        <div ref={container} className="h-full w-full" />
      </div>
      {map && <MapControls map={map} frame={frame} onReset={reset} />}
      {!map && (
        <div className="absolute inset-0 z-10 flex flex-col bg-white">
          {failed ? (
            <Unavailable
              title="Map unavailable"
              description={`The map of ${name} could not be loaded. Check the internet connection.`}
              retryLabel="Reload map"
              onRetry={retry}
            />
          ) : (
            <Loading label="Loading map…">
              <Skeleton className="flex-1" />
            </Loading>
          )}
        </div>
      )}
    </div>
  );
}
