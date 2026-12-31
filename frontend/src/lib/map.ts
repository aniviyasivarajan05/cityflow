import type { Map as MapLibreMap } from "maplibre-gl";

/** MapLibre cannot read CSS variables. */
export function resolveColor(color: string): string {
  const name = /^var\((.+)\)$/.exec(color)?.[1];
  if (!name) return color;
  const styles = getComputedStyle(document.documentElement);
  return styles.getPropertyValue(name).trim() || "#000000";
}

/** Layers added before this one leave place names readable. */
export const getFirstLabelLayer = (map: MapLibreMap) =>
  map.getStyle().layers.find(({ type }) => type === "symbol")?.id;
