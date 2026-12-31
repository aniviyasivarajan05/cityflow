"use client";

import { useCallback } from "react";
import { ProfileLegend, ProfilePlot } from "@/components/analytics/profile-plot";
import { QueryContent } from "@/components/analytics/query-content";
import { Panel } from "@/components/panel";
import { getRoadName, getSensor, type Sensor } from "@/lib/analytics";
import { formatNumber, formatPercent } from "@/lib/format";
import { useQuery } from "@/lib/use-query";

export function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="font-semibold">{value}</dd>
    </div>
  );
}

const showSpeed = (speed: number | null) =>
  speed === null ? "Not available" : `${formatNumber(speed)} km/h`;
const showShare = (share: number | null) =>
  share === null ? "Not available" : formatPercent(share);

interface SensorPanelProps {
  sensorId: string;
  query: string;
  /** Offered as a list, so sensors can be chosen without the map. */
  sensors: Sensor[];
  onSelect: (sensorId: string) => void;
}

export function SensorPanel({ sensorId, query, sensors, onSelect }: SensorPanelProps) {
  const load = useCallback(
    (parameters: string) => getSensor(sensorId, parameters),
    [sensorId],
  );
  const result = useQuery(query, load);
  const options = sensors.toSorted((a, b) => a.sensor_id.localeCompare(b.sensor_id));

  return (
    <Panel
      title="Hourly speed at sensor"
      aside={
        <select
          aria-label="Sensor"
          value={sensorId}
          onChange={(event) => onSelect(event.target.value)}
          className="h-6 rounded-md border border-line bg-white px-2 font-medium"
        >
          {options.map(({ sensor_id }) => (
            <option key={sensor_id}>{sensor_id}</option>
          ))}
        </select>
      }
    >
      <QueryContent
        result={result}
        subject="sensor data"
        skeletonClass="m-4 min-h-72 flex-1"
      >
        {({ sensor, lanes, series }) => (
          <>
            <p className="px-4 pt-3 font-medium">
              {getRoadName(sensor)}, {lanes} {lanes === 1 ? "lane" : "lanes"}
            </p>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 px-4 py-3">
              <Fact
                label="Average speed"
                value={showSpeed(sensor.average_speed_kmh)}
              />
              <Fact label="Free-flow speed" value={showSpeed(sensor.free_flow_kmh)} />
              <Fact
                label="Congestion rate"
                value={showShare(sensor.congestion_rate)}
              />
              <Fact label="Data coverage" value={showShare(sensor.coverage)} />
            </dl>
            {sensor.average_speed_kmh === null ? (
              <p className="border-t border-line p-4 text-ink-muted">
                This sensor has too little usable data for the selected dates and days.
              </p>
            ) : (
              <div className="border-t border-line px-2 pt-3">
                <div className="px-2 pb-1">
                  <ProfileLegend series={series} />
                </div>
                <ProfilePlot
                  title={`Hourly speed at sensor ${sensor.sensor_id}`}
                  series={series}
                  height={264}
                />
              </div>
            )}
          </>
        )}
      </QueryContent>
    </Panel>
  );
}
