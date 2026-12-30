"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import { getRoadName, MIN_COVERAGE, type Sensor } from "@/lib/analytics";
import { formatDecimal } from "@/lib/format";

const ROWS = 10;

const showShare = (share: number) => `${formatDecimal(share * 100)}%`;

interface Column {
  label: string;
  sortValue: (sensor: Sensor) => number | string;
  show: (sensor: Sensor) => string;
  numeric: boolean;
}

const columns: Column[] = [
  {
    label: "Sensor",
    sortValue: ({ sensor_id }) => sensor_id,
    show: ({ sensor_id }) => sensor_id,
    numeric: false,
  },
  {
    label: "Road",
    sortValue: ({ freeway, direction }) =>
      `${String(freeway).padStart(4, "0")}${direction}`,
    show: getRoadName,
    numeric: false,
  },
  {
    label: "Congestion rate",
    sortValue: ({ congestion_rate }) => congestion_rate ?? 0,
    show: ({ congestion_rate }) => showShare(congestion_rate ?? 0),
    numeric: true,
  },
  {
    label: "Speed (km/h)",
    sortValue: ({ average_speed_kmh }) => average_speed_kmh ?? 0,
    show: ({ average_speed_kmh }) => formatDecimal(average_speed_kmh ?? 0),
    numeric: true,
  },
  {
    label: "Of free flow",
    sortValue: ({ speed_ratio }) => speed_ratio ?? 0,
    show: ({ speed_ratio }) => showShare(speed_ratio ?? 0),
    numeric: true,
  },
  {
    label: "Coverage",
    sortValue: ({ coverage }) => coverage,
    show: ({ coverage }) => showShare(coverage),
    numeric: true,
  },
];
const CONGESTION_COLUMN = 2;

/** The API lists the most congested sensors first. */
export const getMostCongested = (sensors: Sensor[]) =>
  sensors
    .filter(
      ({ congestion_rate, coverage }) =>
        congestion_rate !== null && coverage >= MIN_COVERAGE,
    )
    .slice(0, ROWS);

interface SensorTableProps {
  sensors: Sensor[];
  selected: string | null;
  onSelect: (sensorId: string) => void;
}

/** Sorting changes the order of the most congested sensors, not which ones are shown. */
export function SensorTable({ sensors, selected, onSelect }: SensorTableProps) {
  const [sort, setSort] = useState({ column: CONGESTION_COLUMN, descending: true });
  const { sortValue } = columns[sort.column];
  const rows = getMostCongested(sensors).toSorted((a, b) => {
    const [first, second] = [sortValue(a), sortValue(b)];
    const order = first < second ? -1 : first > second ? 1 : 0;
    return sort.descending ? -order : order;
  });
  const SortIcon = sort.descending ? ArrowDown : ArrowUp;

  return (
    <div className="overflow-x-auto">
      <table className="w-full whitespace-nowrap">
        <caption className="sr-only">Most congested sensors</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            {columns.map(({ label, numeric }, index) => {
              const active = sort.column === index;
              return (
                <th
                  key={label}
                  scope="col"
                  aria-sort={
                    active ? (sort.descending ? "descending" : "ascending") : undefined
                  }
                  className={`px-2 py-1 font-medium first:pl-4 last:pr-4 ${numeric ? "text-right" : "text-left"}`}
                >
                  <button
                    type="button"
                    onClick={() =>
                      setSort({
                        column: index,
                        descending: active ? !sort.descending : numeric,
                      })
                    }
                    className={`inline-flex h-6 cursor-pointer items-center gap-1 hover:text-ink ${active ? "text-ink" : ""}`}
                  >
                    {label}
                    {active && <SortIcon aria-hidden="true" className="size-3" />}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((sensor) => (
            <tr
              key={sensor.sensor_id}
              className={`border-b border-line last:border-b-0 ${sensor.sensor_id === selected ? "bg-page" : ""}`}
            >
              {columns.map(({ label, show, numeric }, index) =>
                index === 0 ? (
                  <th
                    key={label}
                    scope="row"
                    className="py-1 pr-2 pl-4 text-left font-medium"
                  >
                    <button
                      type="button"
                      aria-label={`Show sensor ${sensor.sensor_id}`}
                      aria-pressed={sensor.sensor_id === selected}
                      onClick={() => onSelect(sensor.sensor_id)}
                      className="cursor-pointer underline underline-offset-2 aria-pressed:font-semibold"
                    >
                      {show(sensor)}
                    </button>
                  </th>
                ) : (
                  <td
                    key={label}
                    className={`px-2 py-1 last:pr-4 ${numeric ? "text-right" : ""}`}
                  >
                    {show(sensor)}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
