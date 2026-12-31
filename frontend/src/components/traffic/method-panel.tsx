import { ExternalLink } from "@/components/external-link";
import { Panel } from "@/components/panel";
import { formatLongDate, formatNumber, formatPercent } from "@/lib/format";
import { formatValue, type SeedRun, type SimulationInfo } from "@/lib/simulation";

const PROBLEMS: { key: keyof SeedRun; label: string }[] = [
  { key: "never_entered", label: "Vehicles that never entered" },
  { key: "teleported", label: "Vehicles moved on after standing for 5 minutes" },
  { key: "collisions", label: "Overlapping vehicles" },
  { key: "unfinished", label: "Vehicles still driving at 22:00" },
  { key: "gridlock_minutes", label: "Longest gridlock in minutes" },
];

/** For example "12 to 31". */
function formatRange(seeds: SeedRun[], key: keyof SeedRun): string {
  const values = seeds.map((seed) => seed[key]);
  const [low, high] = [Math.min(...values), Math.max(...values)];
  return low === high ? formatNumber(low) : `${formatNumber(low)} to ${formatNumber(high)}`;
}

export function QualityPanel({ info }: { info: SimulationInfo }) {
  const { area, seeds } = info;
  return (
    <Panel title="Quality of the simulation">
      <dl>
        <div className="flex justify-between gap-3 px-4 py-1.5">
          <dt className="text-ink-muted">Road length with a match in the simulation</dt>
          <dd className="font-semibold">{formatPercent(area.matched_length_share)}</dd>
        </div>
        <div className="flex justify-between gap-3 border-t border-line px-4 py-1.5">
          <dt className="text-ink-muted">Road segments without any traffic</dt>
          <dd className="font-semibold">{formatNumber(area.segments_without_traffic)}</dd>
        </div>
        {PROBLEMS.map(({ key, label }) => (
          <div
            key={key}
            className="flex justify-between gap-3 border-t border-line px-4 py-1.5"
          >
            <dt className="text-ink-muted">{label}</dt>
            <dd className="text-right font-semibold">{formatRange(seeds, key)}</dd>
          </div>
        ))}
      </dl>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
        Lowest and highest number in {seeds.length} repetitions with about{" "}
        {formatNumber(info.trips_per_seed)} trips each. They show problems of the
        simulation and not events on the road.
      </p>
    </Panel>
  );
}

export function AssumptionsPanel({ info }: { info: SimulationInfo }) {
  const sourced = info.assumptions.filter(({ basis }) => basis === "sourced").length;
  return (
    <Panel title="Assumptions">
      <p className="p-4">
        There are no traffic counts for the area, so the number, times, routes and kinds of
        vehicles are assumptions. {sourced} of {info.assumptions.length} rest on a
        publication, partly old or about another place. The others are judgement. Some were
        adjusted to a speed survey on Swaraj Round from 2004, so the survey cannot confirm the
        results.
      </p>
      <details className="border-t border-line">
        <summary className="cursor-pointer px-4 py-2 font-medium -outline-offset-2">
          Show all assumptions
        </summary>
        <ul className="max-h-96 overflow-y-auto border-t border-line" tabIndex={0} aria-label="All assumptions">
          {info.assumptions.map(({ key, label, value, basis, reason, source, source_title }) => (
            <li key={key} className="border-b border-line px-4 py-2 last:border-b-0">
              <p className="flex items-baseline justify-between gap-3">
                <span className="font-medium">{label}</span>
                <span className="shrink-0 rounded-sm border border-line px-1.5 text-xs">
                  {basis === "sourced" ? "Sourced" : "Assumed"}
                </span>
              </p>
              <p className="break-words">{formatValue(value)}</p>
              <p className="text-xs text-ink-muted">
                {reason}.
                {source && (
                  <>
                    {" "}
                    <ExternalLink href={source}>{source_title ?? source}</ExternalLink>
                  </>
                )}
              </p>
            </li>
          ))}
        </ul>
      </details>
    </Panel>
  );
}

export function SourceFooter({ info }: { info: SimulationInfo }) {
  return (
    <footer className="space-y-1 text-xs text-ink-muted">
      <p>
        Roads:{" "}
        <ExternalLink href="https://www.openstreetmap.org/copyright">
          © OpenStreetMap contributors
        </ExternalLink>
        , available under the{" "}
        <ExternalLink href="https://opendatacommons.org/licenses/odbl/1-0/">
          Open Database Licence
        </ExternalLink>
        , data from {formatLongDate(info.network_data_date, "Asia/Kolkata")}. Map:{" "}
        <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
        <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>.
        Simulated with{" "}
        <ExternalLink href="https://eclipse.dev/sumo/">{info.program}</ExternalLink>.
        Identifier of the simulated roads and settings: {info.version}.
      </p>
      <p>
        Congested means slower than {formatPercent(info.congestion_ratio)} of free flow.
        Free flow is the average speed on almost empty roads in the simulation. People
        crossing main roads, buses at stops and vehicles stopping at the kerb hold up traffic
        in assumed numbers. Road works, weather and events are not simulated.
      </p>
    </footer>
  );
}
