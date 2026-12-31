import { getLevelName } from "@/lib/congestion";
import { formatDecimal } from "@/lib/format";
import { getClassLabel } from "@/lib/network";
import { getRoadLabel, type NetworkState } from "@/lib/simulation";

const cell = "px-1 text-right sm:px-2 last:pr-4";

interface SlowestRoadsProps {
  state: NetworkState;
  selected: number | null;
  onSelect: (id: number) => void;
}

export function SlowestRoads({ state, selected, onSelect }: SlowestRoadsProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="sr-only">
          Slowest simulated roads from {state.time} to {state.until}
        </caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pr-1 pl-4 text-left font-medium">
              Road segment
            </th>
            {["Of free flow", "Speed, km/h", "Vehicles", "Standing"].map((label) => (
              <th key={label} scope="col" className={`${cell} font-medium`}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {state.slowest.map((road) => (
            <tr
              key={road.id}
              className={`border-b border-line last:border-b-0 ${road.id === selected ? "bg-page" : ""}`}
            >
              <th scope="row" className="py-1 pr-1 pl-4 text-left font-medium">
                <button
                  type="button"
                  aria-pressed={road.id === selected}
                  onClick={() => onSelect(road.id)}
                  className="cursor-pointer text-left underline underline-offset-2 aria-pressed:font-semibold"
                >
                  {getRoadLabel(road)}
                </button>
                <span className="block text-xs font-normal text-ink-muted">
                  {getClassLabel(road.road_class)}, {Math.round(road.length_m)} m
                </span>
              </th>
              <td className={`${cell} font-semibold`}>
                {road.speed_ratio !== null && (
                  <>
                    {formatDecimal(100 * road.speed_ratio)}%
                    <span className="block text-xs font-normal text-ink-muted">
                      {getLevelName(road.speed_ratio)}
                    </span>
                  </>
                )}
              </td>
              <td className={cell}>
                {road.speed_kmh !== null && formatDecimal(road.speed_kmh)}
              </td>
              <td className={cell}>{Math.round(road.vehicles)}</td>
              <td className={cell}>{formatDecimal(road.queue_vehicles)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
