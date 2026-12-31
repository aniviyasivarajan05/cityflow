"use client";

import { useCallback } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Fact } from "@/components/analytics/sensor-panel";
import {
  SensorForecastLegend,
  SensorForecastPlot,
} from "@/components/forecasts/sensor-forecast-plot";
import { Panel } from "@/components/panel";
import { getRoadName } from "@/lib/analytics";
import {
  formatHorizon,
  getSensorForecasts,
  type HorizonForecast,
  type SensorForecasts,
} from "@/lib/forecasts";
import { formatClock, formatDecimal, formatNumber } from "@/lib/format";
import { useQuery } from "@/lib/use-query";

function HorizonTable({ data, horizon }: { data: SensorForecasts; horizon: number }) {
  const isInside = ({ observed_kmh, lower_kmh, upper_kmh }: HorizonForecast) =>
    observed_kmh !== null && observed_kmh >= lower_kmh && observed_kmh <= upper_kmh;
  return (
    <table className="w-full border-t border-line text-right text-xs">
      <caption className="sr-only">
        Forecast at each horizon and observed speed in km/h
      </caption>
      <thead>
        <tr className="text-ink-muted">
          <th scope="col" className="py-1.5 pl-4 text-left font-medium">
            Ahead
          </th>
          <th scope="col" className="py-1.5 font-medium">
            Forecast
          </th>
          <th scope="col" className="py-1.5 font-medium">
            80% interval
          </th>
          <th scope="col" className="py-1.5 pr-4 font-medium">
            Observed
          </th>
        </tr>
      </thead>
      <tbody>
        {data.forecasts.map((row) => (
          <tr
            key={row.horizon_minutes}
            className={`border-t border-line ${row.horizon_minutes === horizon ? "bg-page font-semibold" : ""}`}
          >
            <th scope="row" className="py-1.5 pl-4 text-left font-medium">
              {formatHorizon(row.horizon_minutes)}
            </th>
            <td>{formatDecimal(row.speed_kmh)}</td>
            <td>
              {formatDecimal(row.lower_kmh)} to {formatDecimal(row.upper_kmh)}
            </td>
            <td className="pr-4">
              {row.observed_kmh === null ? (
                "No usable reading"
              ) : (
                <>
                  {formatDecimal(row.observed_kmh)}
                  {!isInside(row) && (
                    <span className="font-normal text-ink-muted"> outside</span>
                  )}
                </>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function LatestSpeed({ data }: { data: SensorForecasts }) {
  // The model uses the latest usable reading of the last hour, so it is shown as such.
  const latest = data.recent.slice(-12).findLast(({ speed_kmh }) => speed_kmh !== null);
  return (
    <Fact
      label={
        latest
          ? `Observed at ${formatClock(latest.time, data.time_zone)}`
          : "Latest observed speed"
      }
      value={
        latest && latest.speed_kmh !== null
          ? `${formatNumber(latest.speed_kmh)} km/h`
          : "Not available"
      }
    />
  );
}

interface SensorForecastPanelProps {
  sensorId: string;
  issuedAt: string;
  horizon: number;
  /** Offered as a list, so sensors can be chosen without the map. */
  sensorIds: string[];
  onSelect: (sensorId: string) => void;
}

export function SensorForecastPanel({
  sensorId,
  issuedAt,
  horizon,
  sensorIds,
  onSelect,
}: SensorForecastPanelProps) {
  const load = useCallback(
    (query: string) => getSensorForecasts(sensorId, query),
    [sensorId],
  );
  const result = useQuery(new URLSearchParams({ issued_at: issuedAt }).toString(), load);
  // A sensor stays selected at times when it has no forecast.
  const options = [...new Set([...sensorIds, sensorId])].toSorted();

  return (
    <Panel
      title="Forecast at sensor"
      aside={
        <select
          aria-label="Sensor"
          value={sensorId}
          onChange={(event) => onSelect(event.target.value)}
          className="h-6 rounded-md border border-line bg-white px-2 font-medium"
        >
          {options.map((id) => (
            <option key={id}>{id}</option>
          ))}
        </select>
      }
    >
      <QueryContent
        result={result}
        subject="sensor forecast"
        skeletonClass="m-4 min-h-96 flex-1"
      >
        {(data) => (
          <>
            <p className="px-4 pt-3 font-medium">
              {getRoadName(data)}, {data.lanes} {data.lanes === 1 ? "lane" : "lanes"}
            </p>
            <dl className="grid grid-cols-2 gap-x-4 px-4 py-3">
              <LatestSpeed data={data} />
              <Fact
                label="Free-flow speed"
                value={
                  data.free_flow_kmh === null
                    ? "Not available"
                    : `${formatNumber(data.free_flow_kmh)} km/h`
                }
              />
            </dl>
            <div className="border-t border-line px-2 pt-3 pb-1">
              <div className="px-2">
                <SensorForecastLegend />
              </div>
              <SensorForecastPlot data={data} />
            </div>
            {data.forecasts.length > 0 ? (
              <HorizonTable data={data} horizon={horizon} />
            ) : (
              <p className="border-t border-line p-4 text-ink-muted">
                There is no forecast for this sensor at this time, because it had no
                usable reading in the hour before or too little training data.
              </p>
            )}
          </>
        )}
      </QueryContent>
    </Panel>
  );
}
