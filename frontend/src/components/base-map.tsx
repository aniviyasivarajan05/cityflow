"use client";

import "maplibre-gl/dist/maplibre-gl.css";
import type { LngLatBoundsLike, Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { MapControls } from "@/components/map-controls";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";
const LOAD_TIMEOUT_MS = 15_000;

/** What the map shows first and after a reset. */
export type MapView =
  | { center: [number, number]; zoom: number }
  | { bounds: LngLatBoundsLike; padding: number };

const getOptions = (view: MapView) =>
  "bounds" in view
    ? { bounds: view.bounds, fitBoundsOptions: { padding: view.padding } }
    : view;

interface BaseMapProps {
  /** Name of the area, used in labels and messages. */
  place: string;
  /** Must be a stable reference, because a new one creates the map again. */
  view: MapView;
  resetLabel: string;
  /** Adds content to a new map. Must be a stable reference. */
  onCreate?: (map: MapLibreMap, maplibre: typeof import("maplibre-gl")) => void;
  /** Rendered over the map once its style and first tile have loaded. */
  children?: (map: MapLibreMap) => ReactNode;
}

export function BaseMap({
  place,
  view,
  resetLabel,
  onCreate,
  children,
}: BaseMapProps) {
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
        ...getOptions(view),
        attributionControl: { compact: false },
        // Keeps page scrolling from being captured by the map.
        cooperativeGestures: true,
        locale: { "Map.Title": `Map of ${place}` },
      });
      created = map;
      map.addControl(new maplibre.ScaleControl(), "top-left");
      onCreate?.(map, maplibre);

      // A failed style is fatal, whereas a failed tile only leaves a gap.
      let styleLoaded = false;
      map.once("style.load", () => {
        styleLoaded = true;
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
  }, [place, view, onCreate, attempt]);

  function reset() {
    if ("bounds" in view) {
      map?.fitBounds(view.bounds, { padding: view.padding, bearing: 0, pitch: 0 });
    } else {
      map?.easeTo({ ...view, bearing: 0, pitch: 0 });
    }
  }

  function retry() {
    setFailed(false);
    setAttempt((current) => current + 1);
  }

  return (
    // Isolated, because MapLibre gives its message about zooming a very high z-index, which
    // would otherwise cover the page header.
    <div ref={frame} className="relative isolate flex-1 bg-white">
      {/* Positioned by a wrapper because MapLibre sets `position` on its container. */}
      <div className="absolute inset-0" inert={!map}>
        <div ref={container} className="h-full w-full" />
      </div>
      {map && (
        <MapControls
          map={map}
          frame={frame}
          resetLabel={resetLabel}
          onReset={reset}
        />
      )}
      {map && children?.(map)}
      {!map && (
        <div className="absolute inset-0 z-10 flex flex-col bg-white">
          {failed ? (
            <Unavailable
              title="Map unavailable"
              description={`The map of ${place} could not be loaded. Check the internet connection.`}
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
