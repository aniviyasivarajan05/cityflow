"use client";

import { ChevronLeft, ChevronRight, type LucideIcon } from "lucide-react";
import { useId, useState } from "react";
import { findOnDate, formatHorizon, type LocalTime } from "@/lib/forecasts";

interface StepButtonProps {
  icon: LucideIcon;
  label: string;
  target?: LocalTime;
  onSelect: (time: string) => void;
}

function StepButton({ icon: Icon, label, target, onSelect }: StepButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={!target}
      onClick={() => target && onSelect(target.time)}
      className="flex size-8 cursor-pointer items-center justify-center rounded-md border border-line bg-white hover:bg-page disabled:cursor-not-allowed disabled:text-ink-muted disabled:opacity-50"
    >
      <Icon aria-hidden="true" className="size-4" strokeWidth={1.5} />
    </button>
  );
}

interface ReplayControlsProps {
  times: LocalTime[];
  /** Index of the selected time. */
  current: number;
  horizons: number[];
  horizon: number;
  onTimeChange: (time: string) => void;
  onHorizonChange: (minutes: number) => void;
}

export function ReplayControls({
  times,
  current,
  horizons,
  horizon,
  onTimeChange,
  onHorizonChange,
}: ReplayControlsProps) {
  const problemId = useId();
  // Holds a date only while it cannot be used, for example during typing.
  const [draft, setDraft] = useState<string | null>(null);
  const { date, clock, time } = times[current];
  const [first, last] = [times[0].date, times[times.length - 1].date];

  function select(next: string) {
    setDraft(null);
    onTimeChange(next);
  }

  function changeDate(value: string) {
    const found = findOnDate(times, value, clock);
    if (found) select(found.time);
    else setDraft(value);
  }

  return (
    <div role="group" aria-label="Forecast selection">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex items-center gap-2">
          <StepButton
            icon={ChevronLeft}
            label="Previous time"
            target={times[current - 1]}
            onSelect={select}
          />
          <input
            type="date"
            aria-label="Date"
            min={first}
            max={last}
            value={draft ?? date}
            aria-invalid={draft !== null}
            aria-describedby={draft === null ? undefined : problemId}
            onChange={(event) => changeDate(event.target.value)}
            className="h-8 w-34 rounded-md border border-line bg-white px-2 aria-invalid:border-danger"
          />
          <select
            aria-label="Time"
            value={time}
            onChange={(event) => select(event.target.value)}
            className="h-8 rounded-md border border-line bg-white px-2"
          >
            {times
              .filter((entry) => entry.date === date)
              .map((entry) => (
                <option key={entry.time} value={entry.time}>
                  {entry.clock}
                </option>
              ))}
          </select>
          <StepButton
            icon={ChevronRight}
            label="Next time"
            target={times[current + 1]}
            onSelect={select}
          />
        </div>
        <div
          role="group"
          aria-label="Forecast horizon"
          className="flex h-8 overflow-hidden rounded-md border border-line bg-white"
        >
          {horizons.map((minutes) => (
            <button
              key={minutes}
              type="button"
              aria-pressed={minutes === horizon}
              onClick={() => onHorizonChange(minutes)}
              className="cursor-pointer border-r border-line px-3 font-medium whitespace-nowrap text-ink-muted -outline-offset-2 last:border-r-0 hover:text-ink aria-pressed:bg-ink aria-pressed:text-white"
            >
              {formatHorizon(minutes)}
            </button>
          ))}
        </div>
      </div>
      <p id={problemId} role="status" className="text-xs text-danger">
        {draft !== null && `Choose a date from ${first} to ${last}.`}
      </p>
    </div>
  );
}
