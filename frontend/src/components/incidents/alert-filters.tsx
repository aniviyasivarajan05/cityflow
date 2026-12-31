import { useId } from "react";
import {
  KINDS,
  NO_FILTERS,
  SEVERITIES,
  STATUSES,
  type AlertFilters,
  type SourceInfo,
} from "@/lib/alerts";

const field =
  "mt-1 h-8 w-full rounded-md border border-line bg-white px-2 aria-invalid:border-danger";

interface SelectProps {
  label: string;
  /** Text of the choice without a filter. */
  all?: string;
  options: Record<string, string>;
  value: string;
  onChange: (value: string) => void;
}

function Select({ label, all, options, value, onChange }: SelectProps) {
  return (
    <label className="block text-xs text-ink-muted">
      {label}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${field} text-sm text-ink`}
      >
        {all && <option value="">{all}</option>}
        {Object.entries(options).map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function findDateProblem(
  { startDate, endDate }: Pick<AlertFilters, "startDate" | "endDate">,
  { first_date, last_date }: Pick<SourceInfo, "first_date" | "last_date">,
): string | null {
  if (!first_date || !last_date) return null;
  const outside = (date: string) => date !== "" && (date < first_date || date > last_date);
  if (outside(startDate) || outside(endDate)) {
    return `Choose dates from ${first_date} to ${last_date}.`;
  }
  return startDate && endDate && startDate > endDate
    ? "The first date must not be after the last date."
    : null;
}

interface FiltersProps {
  info: SourceInfo;
  filters: AlertFilters;
  onChange: (filters: AlertFilters) => void;
}

export function AlertFilterBar({ info, filters, onChange }: FiltersProps) {
  const problemId = useId();
  const problem = findDateProblem(filters, info);
  const set = (values: Partial<AlertFilters>) => onChange({ ...filters, ...values });
  const changed = Object.entries(filters).some(
    ([name, value]) => value !== NO_FILTERS[name as keyof AlertFilters],
  );
  const dateProps = {
    type: "date",
    min: info.first_date ?? undefined,
    max: info.last_date ?? undefined,
    "aria-invalid": problem !== null,
    "aria-describedby": problem ? problemId : undefined,
    className: `${field} text-sm text-ink`,
  };

  return (
    <div role="group" aria-label="Filters" className="px-4 py-3">
      <div className="grid grid-cols-2 items-end gap-3 md:grid-cols-4 xl:grid-cols-7">
        <Select
          label="Kind"
          all="All kinds"
          options={KINDS}
          value={filters.kind}
          onChange={(kind) => set({ kind: kind as AlertFilters["kind"] })}
        />
        <Select
          label="Severity"
          all="All severities"
          options={SEVERITIES}
          value={filters.severity}
          onChange={(severity) => set({ severity: severity as AlertFilters["severity"] })}
        />
        <Select
          label="Status"
          all="All statuses"
          options={STATUSES}
          value={filters.status}
          onChange={(status) => set({ status: status as AlertFilters["status"] })}
        />
        {info.source === "simulated" ? (
          <Select
            label="Day"
            all="All simulated days"
            options={Object.fromEntries(
              (info.simulated_days ?? []).map((day) => [day, `Simulated day ${day}`]),
            )}
            value={filters.simulatedDay}
            onChange={(simulatedDay) => set({ simulatedDay })}
          />
        ) : (
          <>
            <label className="block text-xs text-ink-muted">
              First date
              <input
                {...dateProps}
                value={filters.startDate}
                onChange={(event) => set({ startDate: event.target.value })}
              />
            </label>
            <label className="block text-xs text-ink-muted">
              Last date
              <input
                {...dateProps}
                value={filters.endDate}
                onChange={(event) => set({ endDate: event.target.value })}
              />
            </label>
          </>
        )}
        <Select
          label="Order"
          options={{
            time: info.source === "simulated" ? "By day and time" : "Latest date first",
            severity: "Most severe first",
          }}
          value={filters.sort}
          onChange={(sort) => set({ sort: sort as AlertFilters["sort"] })}
        />
        <button
          type="button"
          disabled={!changed}
          onClick={() => onChange(NO_FILTERS)}
          className="h-8 cursor-pointer rounded-md border border-line bg-white px-3 font-medium hover:bg-page disabled:cursor-default disabled:opacity-60"
        >
          Reset filters
        </button>
      </div>
      <p id={problemId} role="status" className="text-xs text-danger">
        {problem}
      </p>
    </div>
  );
}
