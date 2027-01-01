import type { Map as MapLibreMap } from "maplibre-gl";
import { useLayoutEffect, useRef, type ReactNode } from "react";

const GAP_PX = 12;
const EDGE_PX = 4;

interface MapTooltipProps {
  map: MapLibreMap;
  /** Position of the pointer in the map. */
  x: number;
  y: number;
  children: ReactNode;
}

/** Start of the tooltip along one axis. It opens towards the centre and stays inside. */
export function placeTooltip(pointer: number, size: number, available: number): number {
  const start = pointer > available / 2 ? pointer - GAP_PX - size : pointer + GAP_PX;
  return Math.max(EDGE_PX, Math.min(start, available - size - EDGE_PX));
}

export function MapTooltip({ map, x, y, children }: MapTooltipProps) {
  const element = useRef<HTMLDivElement>(null);
  // The size is known only after the content is drawn, but before the browser shows it.
  useLayoutEffect(() => {
    if (!element.current) return;
    const { clientWidth, clientHeight } = map.getContainer();
    const { offsetWidth, offsetHeight, style } = element.current;
    style.left = `${placeTooltip(x, offsetWidth, clientWidth)}px`;
    style.top = `${placeTooltip(y, offsetHeight, clientHeight)}px`;
  });
  return (
    // At the edge of the map, so that its place does not limit the width of the content
    <div ref={element} className="pointer-events-none absolute top-0 left-0 z-10 w-max">
      {children}
    </div>
  );
}
