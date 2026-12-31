import type { ErrorEvent, Map as MapLibreMap } from "maplibre-gl";
import { useCallback, useEffect, useState } from "react";

type TileNumber = { x: number; y: number; z: number };

/** Properties that MapLibre adds to the errors of a source. */
type TileError = ErrorEvent & {
  sourceId?: string;
  tile?: { tileID: { canonical: TileNumber } };
};

/** Notes the tiles of a source that could not be loaded. */
export function useFailedTiles(map: MapLibreMap, source: string) {
  const [tiles, setTiles] = useState<TileNumber[]>([]);

  useEffect(() => {
    const handleError = (event: TileError) => {
      const number = event.tile?.tileID.canonical;
      if (event.sourceId === source && number) {
        setTiles((failed) => [...failed, number]);
      }
    };
    map.on("error", handleError);
    return () => void map.off("error", handleError);
  }, [map, source]);

  const retry = useCallback(() => {
    setTiles([]);
    // MapLibre requests failed tiles again only if they are named.
    map.refreshTiles(source, tiles);
  }, [map, source, tiles]);

  return { incomplete: tiles.length > 0, retry };
}

export function FailedTilesNote({ onRetry }: { onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="absolute bottom-8 left-4 z-10 rounded-md border border-line bg-white px-3 py-2 text-xs"
    >
      Some roads could not be loaded.{" "}
      <button
        type="button"
        onClick={onRetry}
        className="cursor-pointer font-medium underline underline-offset-2"
      >
        Try again
      </button>
    </div>
  );
}
