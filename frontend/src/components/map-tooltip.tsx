import type { Map as MapLibreMap } from "maplibre-gl";
import type { ReactNode } from "react";

interface MapTooltipProps {
  map: MapLibreMap;
  /** Position of the pointer in the map. */
  x: number;
  y: number;
  children: ReactNode;
}

/** Opens towards the centre, so the tooltip stays inside the map. */
export function MapTooltip({ map, x, y, children }: MapTooltipProps) {
  const { clientWidth, clientHeight } = map.getContainer();
  const shift = (outside: boolean) => (outside ? "calc(-100% - 12px)" : "12px");
  return (
    <div
      className="pointer-events-none absolute z-10"
      style={{
        left: x,
        top: y,
        transform: `translate(${shift(x > clientWidth / 2)}, ${shift(y > clientHeight / 2)})`,
      }}
    >
      {children}
    </div>
  );
}
