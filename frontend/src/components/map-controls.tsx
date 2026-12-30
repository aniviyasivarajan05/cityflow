import {
  LocateFixed,
  Maximize,
  Minimize,
  Minus,
  Plus,
  type LucideIcon,
} from "lucide-react";
import type { Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useState, type RefObject } from "react";

interface ControlButtonProps {
  icon: LucideIcon;
  label: string;
  onClick: () => void;
}

function ControlButton({ icon: Icon, label, onClick }: ControlButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="flex size-8 cursor-pointer items-center justify-center border-b border-line first:rounded-t-md last:rounded-b-md last:border-b-0 hover:bg-page"
    >
      <Icon aria-hidden="true" className="size-4" strokeWidth={1.5} />
    </button>
  );
}

interface MapControlsProps {
  map: MapLibreMap;
  frame: RefObject<HTMLDivElement | null>;
  resetLabel: string;
  onReset: () => void;
}

export function MapControls({ map, frame, resetLabel, onReset }: MapControlsProps) {
  const [fullscreen, setFullscreen] = useState(false);

  useEffect(() => {
    function update() {
      const active = document.fullscreenElement === frame.current;
      setFullscreen(active);
      // With no page behind the map, the wheel and touch can move it directly.
      if (active) map.cooperativeGestures.disable();
      else map.cooperativeGestures.enable();
    }
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, [map, frame]);

  function toggleFullscreen() {
    // The browser may refuse, in which case the map simply stays as it is.
    const change = fullscreen
      ? document.exitFullscreen()
      : frame.current?.requestFullscreen();
    change?.catch(() => {});
  }

  return (
    <div
      role="group"
      aria-label="Map controls"
      className="absolute top-4 right-4 z-10 flex flex-col rounded-md border border-line bg-white"
    >
      <ControlButton icon={Plus} label="Zoom in" onClick={() => map.zoomIn()} />
      <ControlButton icon={Minus} label="Zoom out" onClick={() => map.zoomOut()} />
      <ControlButton icon={LocateFixed} label={resetLabel} onClick={onReset} />
      {document.fullscreenEnabled && (
        <ControlButton
          icon={fullscreen ? Minimize : Maximize}
          label={fullscreen ? "Exit full screen" : "Full screen"}
          onClick={toggleFullscreen}
        />
      )}
    </div>
  );
}
