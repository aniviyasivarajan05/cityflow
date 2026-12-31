"use client";

import { Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { formatDecimal } from "@/lib/format";
import { MOST_ROADS, searchRoads, type Road } from "@/lib/network";
import { useQuery } from "@/lib/use-query";

const DELAY_MS = 250;
const SHORTEST = 2;

interface RoadSearchProps {
  selected: Road | null;
  onSelect: (road: Road | null) => void;
}

export function RoadSearch({ selected, onSelect }: RoadSearchProps) {
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [query, setQuery] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    // Waits until typing pauses, so not every letter causes a request.
    const value = text.trim();
    const timer = setTimeout(
      () => setQuery(value.length >= SHORTEST ? value : null),
      DELAY_MS,
    );
    return () => clearTimeout(timer);
  }, [text]);

  const result = useQuery(query, searchRoads);
  const ready = open && query !== null && query === text.trim();
  const roads = ready && result.status === "success" && !result.refreshing ? result.data.roads : null;

  function close() {
    setText("");
    setOpen(false);
    onSelect(null);
  }

  let message = "";
  if (ready && result.status === "error") message = "The search is unavailable.";
  else if (roads) {
    message =
      roads.length === 0
        ? "No road with this name"
        : roads.length === MOST_ROADS
          ? `Best ${MOST_ROADS} matches`
          : `${roads.length} ${roads.length === 1 ? "road" : "roads"} found`;
  }

  return (
    <div
      role="search"
      className="relative w-full sm:w-72"
      onKeyDown={(event) => event.key === "Escape" && close()}
    >
      <Search
        aria-hidden="true"
        className="pointer-events-none absolute top-2 left-2.5 size-4 text-ink-muted"
        strokeWidth={1.5}
      />
      <input
        ref={input}
        type="search"
        aria-label="Search roads by name"
        placeholder="Search roads by name"
        value={text}
        maxLength={80}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
          if (!event.target.value) onSelect(null);
        }}
        className="h-8 w-full rounded-md border border-line bg-white pr-2 pl-8 placeholder:text-ink-muted"
      />
      <div
        className={
          message
            ? "absolute top-9 right-0 left-0 z-20 rounded-md border border-line bg-white shadow-sm"
            : "sr-only"
        }
      >
        <p role="status" className="px-3 py-2 text-xs text-ink-muted">
          {message}
        </p>
        {roads && roads.length > 0 && (
          <ul className="border-t border-line">
            {roads.map((road) => (
              <li key={road.name} className="border-b border-line last:border-b-0">
                <button
                  type="button"
                  aria-pressed={road.name === selected?.name}
                  onClick={() => {
                    setText(road.name);
                    setOpen(false);
                    onSelect(road);
                    // The list closes, so the focus would be lost.
                    input.current?.focus();
                  }}
                  className="flex w-full cursor-pointer items-baseline justify-between gap-3 px-3 py-1.5 text-left -outline-offset-2 hover:bg-page"
                >
                  <span className="min-w-0 truncate">{road.name}</span>
                  <span className="text-xs whitespace-nowrap text-ink-muted">
                    {formatDecimal(road.length_km)} km
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
