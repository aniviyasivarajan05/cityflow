import { getRoadName } from "@/lib/analytics";
import { getLevelName } from "@/lib/congestion";
import type { SensorForecast } from "@/lib/forecasts";
import { formatDecimal } from "@/lib/format";

const ROWS = 10;

const showSpeed = (speed: number | null) =>
  speed === null ? "None" : formatDecimal(speed);

interface SlowdownTableProps {
  /** Slowest compared with free flow first, as the API returns them. */
  sensors: SensorForecast[];
  /** Local clock times of the forecast and of its target. */
  issuedClock: string;
  targetClock: string;
  selected: string | null;
  onSelect: (sensorId: string) => void;
}

export function SlowdownTable({
  sensors,
  issuedClock,
  targetClock,
  selected,
  onSelect,
}: SlowdownTableProps) {
  const headers = [
    "Latest",
    `Forecast ${targetClock}`,
    "Of free flow",
    `Observed ${targetClock}`,
  ];
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs sm:whitespace-nowrap">
        <caption className="sr-only">
          Largest expected slowdowns, forecast at {issuedClock}, speeds in km/h
        </caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pr-1 pl-4 sm:pr-2 text-left font-medium">
              Sensor
            </th>
            <th scope="col" className="px-1 sm:px-2 text-left font-medium max-sm:hidden">
              Road
            </th>
            {headers.map((label) => (
              <th
                key={label}
                scope="col"
                className="px-1 sm:px-2 text-right font-medium last:pr-4"
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sensors.slice(0, ROWS).map((sensor) => (
            <tr
              key={sensor.sensor_id}
              className={`border-b border-line last:border-b-0 ${sensor.sensor_id === selected ? "bg-page" : ""}`}
            >
              <th scope="row" className="py-1 pr-1 pl-4 sm:pr-2 text-left font-medium">
                <button
                  type="button"
                  aria-label={`Show sensor ${sensor.sensor_id}`}
                  aria-pressed={sensor.sensor_id === selected}
                  onClick={() => onSelect(sensor.sensor_id)}
                  className="cursor-pointer underline underline-offset-2 aria-pressed:font-semibold"
                >
                  {sensor.sensor_id}
                </button>
                <span className="block text-xs font-normal whitespace-nowrap text-ink-muted sm:hidden">
                  {getRoadName(sensor)}
                </span>
              </th>
              <td className="px-1 sm:px-2 max-sm:hidden">{getRoadName(sensor)}</td>
              <td className="px-1 sm:px-2 text-right">{showSpeed(sensor.latest_kmh)}</td>
              <td className="px-1 sm:px-2 text-right font-semibold">
                {showSpeed(sensor.speed_kmh)}
              </td>
              <td className="px-1 sm:px-2 text-right">
                {formatDecimal(sensor.speed_ratio * 100)}%
                <span className="block text-xs text-ink-muted">
                  {getLevelName(sensor.speed_ratio)}
                </span>
              </td>
              <td className="pr-4 pl-1 text-right sm:pl-2">{showSpeed(sensor.observed_kmh)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
