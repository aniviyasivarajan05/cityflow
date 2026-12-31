import { RouteLine } from "@/components/routes/route-line";
import { formatPercent } from "@/lib/format";
import {
  formatChange,
  formatDistance,
  formatDuration,
  formatEmissions,
  type RoutePlan,
} from "@/lib/routes";

const number = "py-2 pr-3 text-right whitespace-nowrap";

interface RouteComparisonProps {
  plan: RoutePlan;
  selected: number;
  onSelect: (index: number) => void;
}

export function RouteComparison({ plan, selected, onSelect }: RouteComparisonProps) {
  const { routes, original } = plan;
  const route = routes[selected];
  return (
    <>
      <table className="w-full">
        <caption className="sr-only">Routes by time, distance and CO₂</caption>
        <thead className="text-xs text-ink-muted">
          <tr className="border-b border-line">
            <th scope="col" className="py-2 pl-4 text-left font-medium">
              Route
            </th>
            <th scope="col" className={`${number} font-medium`}>
              Time
            </th>
            <th scope="col" className={`${number} font-medium`}>
              Distance
            </th>
            <th scope="col" className={`${number} pr-4 font-medium`}>
              CO₂
            </th>
          </tr>
        </thead>
        <tbody>
          {routes.map((item, index) => (
            <tr
              key={item.segment_ids.join()}
              className={`border-b border-line ${index === selected ? "bg-page" : ""}`}
            >
              <th scope="row" className="pl-4 text-left font-normal">
                <label className="flex cursor-pointer items-center gap-2 py-2">
                  <input
                    type="radio"
                    name="route"
                    checked={index === selected}
                    onChange={() => onSelect(index)}
                    className="size-3.5 accent-ink"
                  />
                  <span className="font-semibold">{index + 1}</span>
                  <RouteLine index={index} />
                </label>
              </th>
              <td className={`${number} font-semibold`}>{formatDuration(item.duration_s)}</td>
              <td className={number}>{formatDistance(item.distance_m)}</td>
              <td className={`${number} pr-4`}>{formatEmissions(item.co2_g)}</td>
            </tr>
          ))}
        </tbody>
        {original && (
          <tfoot>
            <tr className="border-b border-line text-ink-muted">
              <th scope="row" className="py-2 pl-4 text-left font-normal">
                Without closures
              </th>
              <td className={number}>{formatDuration(original.duration_s)}</td>
              <td className={number}>{formatDistance(original.distance_m)}</td>
              <td className={`${number} pr-4`}>{formatEmissions(original.co2_g)}</td>
            </tr>
            <tr className="border-b border-line">
              <th scope="row" className="py-2 pl-4 text-left font-medium">
                Change, route {selected + 1}
              </th>
              <td className={number}>
                {formatChange(route.duration_s, original.duration_s, "min")}
              </td>
              <td className={number}>
                {formatChange(route.distance_m, original.distance_m, "km")}
              </td>
              <td className={`${number} pr-4`}>
                {formatChange(route.co2_g, original.co2_g, "g")}
              </td>
            </tr>
          </tfoot>
        )}
      </table>
      <div className="space-y-1 px-4 py-3 text-xs text-ink-muted">
        {routes.length === 1 && <p>No other route is different enough and similarly good.</p>}
        <p>
          Route {selected + 1}: speeds are assumed on{" "}
          {formatPercent(Math.round(route.assumed_speed_share * 100) / 100)} of the way.
          {route.overlap < 1 &&
            ` Shares ${formatPercent(Math.round(route.overlap * 100) / 100)} with route 1.`}
        </p>
        {route.unclear_gates.length > 0 && (
          <p className="font-medium text-warning">
            Passes {route.unclear_gates.length}{" "}
            {route.unclear_gates.length === 1 ? "gate" : "gates"} that may be closed. Public
            access is not mapped.
          </p>
        )}
      </div>
    </>
  );
}
