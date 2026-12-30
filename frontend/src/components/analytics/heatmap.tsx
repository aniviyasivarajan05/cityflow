"use client";

import { useState, type KeyboardEvent } from "react";
import { ChartTooltip } from "@/components/analytics/chart-tooltip";
import { CONGESTION_STEPS, getStep, type HeatmapCell } from "@/lib/analytics";
import { formatHour, formatNumber, formatPercent } from "@/lib/format";

const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];
const HOURS = Array.from({ length: 24 }, (_, hour) => hour);
const LABELLED_HOURS = 6;
const HEADER_PX = 21;
const GRID_PX = 203;
const MAX_ROW_PX = 48;
const MOVES: Record<string, [number, number]> = {
  ArrowUp: [-1, 0],
  ArrowDown: [1, 0],
  ArrowLeft: [0, -1],
  ArrowRight: [0, 1],
};

const describeSpeed = (speed: number | null) =>
  speed === null ? "Not available" : `${formatNumber(speed)} km/h`;
const describeRate = (rate: number | null) =>
  rate === null ? "Not available" : formatPercent(rate);

/** Cells show details on hover and tap, or with the arrow keys once focused. */
export function Heatmap({ cells }: { cells: HeatmapCell[] }) {
  const [position, setPosition] = useState<[number, number] | null>(null);
  const days = [...new Set(cells.map(({ iso_weekday }) => iso_weekday))];
  const rows = days.map((day) => cells.filter((cell) => cell.iso_weekday === day));
  // Fewer days get taller rows, so the grid still fills its panel.
  const rowHeight = Math.min(Math.floor(GRID_PX / rows.length), MAX_ROW_PX) - 1;
  // The selection can change to fewer days while a cell is active.
  const active = position && rows[position[0]]?.[position[1]];

  function move(event: KeyboardEvent) {
    const step = MOVES[event.key];
    if (event.key === "Escape") setPosition(null);
    if (!step) return;
    event.preventDefault();
    setPosition((current) => {
      const [row, column] = current ?? [0, 0];
      return [
        Math.min(Math.max(row + step[0], 0), rows.length - 1),
        Math.min(Math.max(column + step[1], 0), HOURS.length - 1),
      ];
    });
  }

  return (
    <div>
      <div className="relative">
      <table
        tabIndex={0}
        onKeyDown={move}
        onFocus={() => setPosition((current) => current ?? [0, 0])}
        onBlur={() => setPosition(null)}
        onPointerLeave={() => setPosition(null)}
        className="w-full table-fixed border-separate border-spacing-px text-xs"
      >
        <caption className="sr-only">
          Share of congested readings by weekday and hour, local time in California
        </caption>
        <thead>
          <tr className="text-ink-muted">
            <th scope="col" className="w-9">
              <span className="sr-only">Day</span>
            </th>
            {HOURS.map((hour) => (
              <th
                key={hour}
                scope="col"
                className="h-5 text-left font-normal whitespace-nowrap"
              >
                {hour % LABELLED_HOURS === 0 ? (
                  formatHour(hour)
                ) : (
                  <span className="sr-only">{formatHour(hour)}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={days[rowIndex]}>
              <th scope="row" className="text-left font-normal text-ink-muted">
                <abbr title={WEEKDAYS[days[rowIndex] - 1]} className="no-underline">
                  {WEEKDAYS[days[rowIndex] - 1].slice(0, 3)}
                </abbr>
              </th>
              {row.map(({ hour, congestion_rate: rate }) => (
                <td
                  key={hour}
                  onPointerEnter={() => setPosition([rowIndex, hour])}
                  onPointerDown={() => setPosition([rowIndex, hour])}
                  className={`rounded-xs ${rate === null ? "border border-line" : ""} ${
                    position?.[0] === rowIndex && position[1] === hour
                      ? "outline-2 outline-brand"
                      : ""
                  }`}
                  style={{
                    height: rowHeight,
                    background:
                      rate === null
                        ? undefined
                        : getStep(CONGESTION_STEPS, rate).color,
                  }}
                >
                  <span className="sr-only">{describeRate(rate)}</span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {position && active && (
        <div
          role="status"
          className="pointer-events-none absolute z-10"
          style={{
            // The tooltip moves from right of the cell to left of it across the day.
            left: `calc(2.25rem + (100% - 2.25rem) * ${(position[1] + 0.5) / 24})`,
            top: `${HEADER_PX + (position[0] + 1) * (rowHeight + 1) + 6}px`,
            transform: `translateX(-${(position[1] / 23) * 100}%)`,
          }}
        >
          <ChartTooltip
            title={`${WEEKDAYS[active.iso_weekday - 1]}, ${formatHour(active.hour)} to ${formatHour((active.hour + 1) % 24)}`}
            rows={[
              {
                label: "of readings congested",
                value: describeRate(active.congestion_rate),
              },
              {
                label: "average speed",
                value: describeSpeed(active.average_speed_kmh),
              },
            ]}
          />
        </div>
      )}
      </div>
      <p className="mt-2 text-center text-xs text-ink-muted">Local time in California</p>
    </div>
  );
}
