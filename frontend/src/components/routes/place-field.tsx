"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { formatDecimal } from "@/lib/format";
import { MOST_ROADS, searchRoads } from "@/lib/network";
import type { Place } from "@/lib/routes";
import { useQuery } from "@/lib/use-query";

const DELAY_MS = 250;
const SHORTEST = 2;

interface PlaceFieldProps {
  label: string;
  /** The letter of the marker on the map. */
  letter: string;
  place: Place | null;
  onChange: (place: Place | null) => void;
}

/** Finds a road by its name. Shows the place also if it was chosen on the map. */
export function PlaceField({ label, letter, place, onChange }: PlaceFieldProps) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  /** What is being typed, or null while the field shows the chosen place. */
  const [text, setText] = useState<string | null>(null);
  const [query, setQuery] = useState<string | null>(null);
  const [active, setActive] = useState(0);

  useEffect(() => {
    // Waits until typing pauses, so not every letter causes a request.
    const value = text?.trim() ?? "";
    const timer = setTimeout(
      () => setQuery(value.length >= SHORTEST ? value : null),
      DELAY_MS,
    );
    return () => clearTimeout(timer);
  }, [text]);

  const result = useQuery(query, searchRoads);
  const ready = text !== null && query !== null && query === text.trim();
  const roads =
    ready && result.status === "success" && !result.refreshing ? result.data.roads : [];
  const open = roads.length > 0;

  let message = "";
  if (ready && result.status === "error") message = "The search is unavailable.";
  else if (ready && result.status === "success" && !result.refreshing) {
    message =
      roads.length === 0
        ? "No road with this name"
        : roads.length === MOST_ROADS
          ? `Best ${MOST_ROADS} matches`
          : `${roads.length} ${roads.length === 1 ? "road" : "roads"} found`;
  }

  function choose(index: number) {
    const road = roads[index];
    if (!road) return;
    onChange({ ...road.middle, label: road.name });
    setText(null);
  }

  function handleKeyDown(event: React.KeyboardEvent) {
    if (event.key === "Escape") setText(null);
    if (!open) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((active + step + roads.length) % roads.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(active);
    }
  }

  return (
    <div className="flex items-center gap-2">
      <span
        aria-hidden="true"
        className="flex size-6 shrink-0 items-center justify-center rounded-full bg-ink text-xs font-semibold text-white"
      >
        {letter}
      </span>
      <div className="relative min-w-0 flex-1">
        <label htmlFor={id} className="sr-only">
          {label}
        </label>
        <input
          ref={input}
          id={id}
          type="text"
          role="combobox"
          autoComplete="off"
          aria-expanded={open}
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          aria-activedescendant={open ? `${id}-${active}` : undefined}
          placeholder={`${label}: road name or map`}
          value={text ?? place?.label ?? ""}
          maxLength={80}
          onChange={(event) => {
            setText(event.target.value);
            setActive(0);
          }}
          onKeyDown={handleKeyDown}
          onBlur={() => setText(null)}
          className="h-8 w-full rounded-md border border-line bg-white pr-8 pl-2.5 text-ellipsis placeholder:text-ink-muted"
        />
        {place && (
          <button
            type="button"
            aria-label={`Clear ${label.toLowerCase()}`}
            title={`Clear ${label.toLowerCase()}`}
            onClick={() => {
              onChange(null);
              input.current?.focus();
            }}
            className="absolute top-0 right-0 flex size-8 cursor-pointer items-center justify-center text-ink-muted hover:text-ink"
          >
            <X aria-hidden="true" className="size-4" strokeWidth={1.5} />
          </button>
        )}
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
          <ul id={`${id}-list`} role="listbox" aria-label="Roads">
            {roads.map((road, index) => (
              <li
                key={road.name}
                id={`${id}-${index}`}
                role="option"
                aria-selected={index === active}
                // Keeps the focus in the field, which would close the list otherwise.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => choose(index)}
                className="flex cursor-pointer items-baseline justify-between gap-3 border-t border-line px-3 py-1.5 hover:bg-page aria-selected:bg-page"
              >
                <span className="min-w-0 truncate">{road.name}</span>
                <span className="text-xs whitespace-nowrap text-ink-muted">
                  {formatDecimal(road.length_km)} km
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
