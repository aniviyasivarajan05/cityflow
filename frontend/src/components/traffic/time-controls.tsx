"use client";

import { Pause, Play } from "lucide-react";
import { useId } from "react";

interface TimeControlsProps {
  /** Start of every interval as HH:MM. */
  times: string[];
  current: number;
  playing: boolean;
  onChange: (index: number) => void;
  onPlayingChange: (playing: boolean) => void;
}

export function TimeControls({
  times,
  current,
  playing,
  onChange,
  onPlayingChange,
}: TimeControlsProps) {
  const id = useId();
  const Icon = playing ? Pause : Play;
  const last = times.length - 1;
  // One label for every fourth hour, placed below its position on the slider
  const marks = times.flatMap((time, index) =>
    time.endsWith(":00") && (index / 4) % 4 === 0 ? [{ time, index }] : [],
  );
  return (
    <div role="group" aria-label="Time of day" className="flex min-w-0 flex-1 items-center gap-4">
      <button
        type="button"
        onClick={() => onPlayingChange(!playing)}
        className="flex h-8 w-24 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-md border border-line bg-white font-medium hover:bg-page"
      >
        <Icon aria-hidden="true" className="size-4 text-brand" strokeWidth={1.5} />
        {playing ? "Pause" : "Play"}
      </button>
      <div className="min-w-0 flex-1">
        <label htmlFor={id} className="sr-only">
          Time
        </label>
        <input
          id={id}
          type="range"
          min={0}
          max={last}
          step={1}
          value={current}
          aria-valuetext={times[current]}
          onChange={(event) => onChange(Number(event.target.value))}
          className="block h-6 w-full cursor-pointer accent-ink"
        />
        <div aria-hidden="true" className="relative mx-2 h-4 text-xs text-ink-muted">
          {marks.map(({ time, index }) => (
            <span
              key={time}
              className="absolute -translate-x-1/2"
              style={{ left: `${(100 * index) / last}%` }}
            >
              {time}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
