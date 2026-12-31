import { Panel } from "@/components/panel";
import { formatDecimal, formatNumber, formatPercent } from "@/lib/format";
import {
  getClassLabel,
  ROAD_GROUPS,
  type AttributeName,
  type NetworkSummary,
} from "@/lib/network";

export function ClassLengths({ summary }: { summary: NetworkSummary }) {
  const longest = Math.max(...summary.classes.map(({ length_km }) => length_km));
  return (
    <Panel
      title="Length by road class"
      aside={<p className="text-xs text-ink-muted">Kilometres and share of the total</p>}
    >
      <table className="mx-4 my-2">
        <caption className="sr-only">Length by road class</caption>
        <thead className="sr-only">
          <tr>
            <th scope="col">Class</th>
            <th scope="col">Length</th>
            <th scope="col">Share</th>
          </tr>
        </thead>
        <tbody>
          {summary.classes.map(({ road_class, road_group, length_km }) => (
            <tr key={road_class}>
              <th scope="row" className="w-full py-1 text-left font-normal">
                {getClassLabel(road_class)}
                <span
                  aria-hidden="true"
                  className="mt-1 block h-1.5 min-w-px rounded-xs"
                  style={{
                    width: `${(100 * length_km) / longest}%`,
                    background: ROAD_GROUPS.find(({ key }) => key === road_group)?.color,
                  }}
                />
              </th>
              <td className="py-1 pl-4 text-right align-top font-semibold whitespace-nowrap">
                {formatDecimal(length_km)} km
              </td>
              <td className="py-1 pl-3 text-right align-top whitespace-nowrap text-ink-muted">
                {formatDecimal((100 * length_km) / summary.length_km)}%
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

const ATTRIBUTES: { key: AttributeName; label: string; otherwise: string }[] = [
  { key: "name", label: "Name", otherwise: "No name shown" },
  { key: "oneway", label: "Direction", otherwise: "Two-way" },
  { key: "lanes", label: "Lanes", otherwise: "1 or 2, by class and direction" },
  { key: "speed", label: "Speed limit", otherwise: "By road class" },
  { key: "bridge", label: "Bridge", otherwise: "Not a bridge" },
];

export function ValueSources({ summary }: { summary: NetworkSummary }) {
  return (
    <Panel
      title="Mapped and assumed values"
      aside={
        <ul aria-label="Legend" className="flex gap-4 text-xs">
          <li className="flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-xs bg-road-primary" />
            Mapped
          </li>
          <li className="flex items-center gap-1.5">
            <span className="h-2.5 w-4 rounded-xs border border-dashed border-ink-muted" />
            Not mapped
          </li>
        </ul>
      }
    >
      <ul className="space-y-3 px-4 py-3">
        {ATTRIBUTES.map(({ key, label, otherwise }) => {
          const share = summary.sources[key].mapped_length_share;
          return (
            <li key={key}>
              <div className="flex items-baseline justify-between gap-4">
                <span>{label}</span>
                <span className="font-semibold">{formatPercent(share)} mapped</span>
              </div>
              <div
                aria-hidden="true"
                className="mt-1 h-2.5 rounded-xs border border-dashed border-ink-muted"
              >
                <div
                  className="h-full min-w-px bg-road-primary"
                  style={{ width: `${100 * share}%` }}
                />
              </div>
              <p className="mt-0.5 text-xs text-ink-muted">Otherwise: {otherwise}</p>
            </li>
          );
        })}
      </ul>
      <p className="mt-auto border-t border-line px-4 py-2 text-xs text-ink-muted">
        Shares of the road length. Assumed speeds are free-flow estimates and not legal
        limits.
      </p>
    </Panel>
  );
}

const REASONS = {
  one_direction_only: "Can only be entered or only be left, mostly at the edge of the area",
  not_connected: "Not connected with the main network",
};

export function Exclusions({ summary }: { summary: NetworkSummary }) {
  const { excluded, routing } = summary;
  const rows = [
    ...Object.entries(excluded.reasons).map(([reason, part]) => ({
      label: REASONS[reason as keyof typeof REASONS],
      length: part.length_km,
    })),
    ...Object.entries(excluded.roads_left_out).map(([reason, part]) => ({
      label: `Not stored: ${reason}`,
      length: part.length_km,
    })),
  ];
  return (
    <Panel title="Routing network">
      <div className="px-4 py-3">
        <p>
          <span className="text-2xl font-semibold">
            {formatNumber((100 * routing.length_km) / summary.length_km)}%
          </span>{" "}
          of the road length
        </p>
        <p className="mt-1 text-ink-muted">
          From every point of this part, every other point can be reached. It has{" "}
          {formatNumber(routing.length_km)} km of roads and{" "}
          {formatNumber(routing.segments)} segments.
        </p>
      </div>
      <table className="mb-2 w-full">
        <caption className="border-y border-line px-4 py-2 text-left text-xs font-medium text-ink-muted">
          Excluded roads
        </caption>
        <tbody>
          {rows.map(({ label, length }) => (
            <tr key={label}>
              <th scope="row" className="py-1.5 pl-4 text-left font-normal">
                {label}
              </th>
              <td className="py-1.5 pr-4 pl-3 text-right align-top font-semibold whitespace-nowrap">
                {formatDecimal(length)} km
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
