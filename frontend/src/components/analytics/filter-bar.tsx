"use client";

import { useId, useState } from "react";
import type { Dataset, DayType, Filters } from "@/lib/analytics";

const DAY_TYPES: { value: DayType; label: string }[] = [
  { value: "all", label: "All days" },
  { value: "weekday", label: "Weekdays" },
  { value: "weekend", label: "Weekends" },
];

function findProblem(start: string, end: string, dataset: Dataset): string | null {
  const { first_date: first, last_date: last } = dataset;
  const inside = (date: string) => date >= first && date <= last;
  if (!inside(start) || !inside(end)) {
    return `Choose dates from ${first} to ${last}.`;
  }
  return start > end ? "The start date must not be after the end date." : null;
}

interface FilterBarProps {
  filters: Filters;
  /** Undefined until the first response, which gives the range of dates. */
  dataset?: Dataset;
  onChange: (filters: Filters) => void;
}

export function FilterBar({ filters, dataset, onChange }: FilterBarProps) {
  const problemId = useId();
  // Kept apart from the filters, since dates are incomplete while they are typed.
  const [draft, setDraft] = useState<{ start?: string; end?: string }>({});
  const start = draft.start ?? dataset?.first_date ?? "";
  const end = draft.end ?? dataset?.last_date ?? "";
  const problem = dataset ? findProblem(start, end, dataset) : null;

  function changeDates(next: { start?: string; end?: string }) {
    const dates = { start, end, ...next };
    setDraft(dates);
    if (dataset && !findProblem(dates.start, dates.end, dataset)) {
      onChange({ ...filters, startDate: dates.start, endDate: dates.end });
    }
  }

  const inputProps = {
    type: "date",
    min: dataset?.first_date,
    max: dataset?.last_date,
    disabled: !dataset,
    "aria-invalid": problem !== null,
    "aria-describedby": problem ? problemId : undefined,
    className:
      "h-8 w-34 rounded-md border border-line bg-white px-2 aria-invalid:border-danger",
  };

  return (
    <div role="group" aria-label="Filters">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex items-center gap-2">
          <input
            {...inputProps}
            aria-label="Start date"
            value={start}
            onChange={(event) => changeDates({ start: event.target.value })}
          />
          <span className="text-ink-muted">to</span>
          <input
            {...inputProps}
            aria-label="End date"
            value={end}
            onChange={(event) => changeDates({ end: event.target.value })}
          />
        </div>
        <div
          role="group"
          aria-label="Days"
          className="flex h-8 overflow-hidden rounded-md border border-line bg-white"
        >
          {DAY_TYPES.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={filters.dayType === value}
              onClick={() => onChange({ ...filters, dayType: value })}
              className="cursor-pointer border-r border-line px-3 font-medium text-ink-muted -outline-offset-2 last:border-r-0 hover:text-ink aria-pressed:bg-ink aria-pressed:text-white"
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <p id={problemId} role="status" className="text-xs text-danger">
        {problem}
      </p>
    </div>
  );
}
