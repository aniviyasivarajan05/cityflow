"use client";

import type { ReactNode } from "react";
import { useTimeZone } from "@/components/city-provider";
import type { Series } from "@/components/hourly-plot";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import { SourceNote } from "@/components/source-note";
import type { Hourly } from "@/lib/api";
import { formatClock, formatNumber } from "@/lib/format";
import { LIVE_DATA_REFRESH_MS } from "@/lib/refresh";
import { useRequest } from "@/lib/use-request";

function Legend<T>({ series }: { series: Series<T>[] }) {
  return (
    <ul aria-label="Legend" className="flex gap-4 text-xs">
      {series.map(({ key, label, color, shape }) => (
        <li key={key} className="flex items-center gap-2">
          <span
            className={shape === "bar" ? "size-2.5 rounded-xs" : "h-0.5 w-4"}
            style={{ background: color }}
          />
          {label}
        </li>
      ))}
    </ul>
  );
}

interface HourTableProps<T> {
  title: string;
  hours: T[];
  series: Series<T>[];
  timeZone?: string;
}

function HourTable<T extends { time: string }>({
  title,
  hours,
  series,
  timeZone,
}: HourTableProps<T>) {
  return (
    <details className="border-t border-line text-xs">
      <summary className="cursor-pointer px-4 py-2 font-medium">
        Hourly values
      </summary>
      <div className="max-h-64 overflow-auto px-4 pb-3">
        <table className="w-full text-right">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="text-ink-muted">
              <th scope="col" className="py-1 text-left font-medium">
                Time
              </th>
              {series.map(({ key, label, unit }) => (
                <th key={key} scope="col" className="py-1 font-medium">
                  {label} ({unit})
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {hours.map((hour) => (
              <tr key={hour.time} className="border-t border-line">
                <th scope="row" className="py-1 text-left font-normal">
                  {formatClock(hour.time, timeZone)}
                </th>
                {series.map(({ key }) => (
                  <td key={key} className="py-1">
                    {hour[key] === null
                      ? "Not available"
                      : formatNumber(Number(hour[key]))}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

interface ForecastPanelProps<T> {
  title: string;
  /** Must be a stable reference. */
  request: () => Promise<Hourly<T>>;
  series: Series<T>[];
  children: (hours: T[], timeZone: string | undefined) => ReactNode;
}

export function ForecastPanel<T extends { time: string }>({
  title,
  request,
  series,
  children,
}: ForecastPanelProps<T>) {
  const { state, retry } = useRequest(request, LIVE_DATA_REFRESH_MS);
  const timeZone = useTimeZone();

  return (
    <Panel title={title} aside={<Legend series={series} />}>
      {state.status === "loading" && (
        <Loading label={`Loading ${title}…`}>
          <Skeleton className="m-4 h-72" />
        </Loading>
      )}
      {state.status === "error" && (
        <Unavailable
          title="Forecast unavailable"
          description="Hourly values could not be loaded."
          retryLabel="Reload forecast"
          onRetry={retry}
        />
      )}
      {state.status === "success" && (
        <>
          <div className="flex-1 px-2 py-2">
            {children(state.data.hours, timeZone)}
          </div>
          <HourTable
            title={title}
            hours={state.data.hours}
            series={series}
            timeZone={timeZone}
          />
          <SourceNote
            data={state.data}
            kind={
              state.data.interpolated
                ? "Modelled forecast, interpolated to local hours"
                : "Modelled forecast"
            }
            stale={state.stale}
          />
        </>
      )}
    </Panel>
  );
}
