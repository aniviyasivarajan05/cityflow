"use client";

import type { Map as MapLibreMap } from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import { BaseMap, type MapView } from "@/components/base-map";
import {
  KIND_LABELS,
  type ListedSignal,
  type SignalJunction,
  type SignalKind,
} from "@/lib/signals";

const VIEW: MapView = {
  bounds: [
    [76.203, 10.516],
    [76.224, 10.539],
  ],
  padding: 24,
};

/** The kinds differ by outline and filling, not only by colour. */
const MARKS: Record<SignalKind, string> = {
  mapped: "border-solid border-ink bg-ink text-white",
  guessed: "border-solid border-ink bg-white text-ink",
  hypothetical: "border-dashed border-ink bg-white text-ink",
};
const mark =
  "flex size-7 items-center justify-center rounded-full border-2 text-xs font-semibold";

export function SignalMark({ kind, text }: { kind: SignalKind; text: string }) {
  return (
    <span aria-hidden="true" className={`${mark} shrink-0 ${MARKS[kind]}`}>
      {text}
    </span>
  );
}

interface MarksProps {
  map: MapLibreMap;
  junctions: SignalJunction[];
  /** Signals that are not compared. */
  others: ListedSignal[];
  selected: string;
  onSelect: (key: string) => void;
}

function SignalMarks({ map, junctions, others, selected, onSelect }: MarksProps) {
  // The marks are elements of the page, so they follow every movement of the map.
  const [, setMoves] = useState(0);
  useEffect(() => {
    const update = () => setMoves((count) => count + 1);
    map.on("move", update);
    map.on("resize", update);
    return () => {
      map.off("move", update);
      map.off("resize", update);
    };
  }, [map]);

  const place = ({ longitude, latitude }: { longitude: number; latitude: number }) => {
    const { x, y } = map.project([longitude, latitude]);
    return { left: x, top: y };
  };
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden">
      {others.map((signal) => (
        <span
          key={signal.signal}
          role="img"
          aria-label={`${KIND_LABELS[signal.kind]}, not compared: ${signal.roads.join(", ")}`}
          title={`${KIND_LABELS[signal.kind]}, not compared`}
          className="pointer-events-auto absolute -translate-1/2"
          style={place(signal)}
        >
          <SignalMark kind={signal.kind} text="?" />
        </span>
      ))}
      {junctions.map((junction, index) => (
        <button
          key={junction.key}
          type="button"
          aria-pressed={junction.key === selected}
          aria-label={`${index + 1}, ${junction.name}, ${KIND_LABELS[junction.kind].toLowerCase()}`}
          title={`${junction.name}, ${KIND_LABELS[junction.kind].toLowerCase()}`}
          onClick={() => onSelect(junction.key)}
          className="pointer-events-auto absolute -translate-1/2 cursor-pointer rounded-full aria-pressed:ring-4 aria-pressed:ring-brand"
          style={place(junction)}
        >
          <SignalMark kind={junction.kind} text={String(index + 1)} />
        </button>
      ))}
    </div>
  );
}

export function SignalMap({
  signals,
  ...props
}: Omit<MarksProps, "map" | "others"> & { signals: ListedSignal[] }) {
  const others = useMemo(() => signals.filter(({ kind }) => kind === "guessed"), [signals]);
  return (
    <BaseMap place="central Thrissur" view={VIEW} resetLabel="Show all signals">
      {(map) => <SignalMarks map={map} others={others} {...props} />}
    </BaseMap>
  );
}

export function SignalLegend() {
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {(["mapped", "guessed", "hypothetical"] as const).map((kind) => (
        <li key={kind} className="flex items-center gap-1.5">
          <SignalMark kind={kind} text={kind === "guessed" ? "?" : ""} />
          {KIND_LABELS[kind]}
          {kind === "hypothetical" && " (does not exist)"}
        </li>
      ))}
    </ul>
  );
}
