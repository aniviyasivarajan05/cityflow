import type { ReactNode } from "react";
import { Panel } from "@/components/panel";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import {
  formatChange,
  formatWhole,
  type Difference,
  type FigureName,
  type JunctionQueue,
  type Outcome,
  type ScenarioResults,
  type TwinInfo,
  type TwinRoad,
} from "@/lib/digital-twin";
import { formatDecimal, formatPercent } from "@/lib/format";
import { getClassLabel } from "@/lib/network";
import { formatSpread, getRoadLabel, type Spread } from "@/lib/simulation";

const cell = "px-1.5 py-1.5 text-right align-top sm:px-2 last:pr-4";
const rowHeader = "py-1.5 pr-1 pl-4 text-left align-top font-medium";

const describeUnclear = (seeds: number) =>
  `Not clear with ${seeds} ${seeds === 1 ? "repetition" : "repetitions"}`;

export function assess({ clear, change, seeds }: Difference): string {
  if (change.mean === null) return "Not available";
  if (clear) return change.mean > 0 ? "Clear increase" : "Clear decrease";
  return change.mean === 0 ? "No difference" : describeUnclear(seeds);
}

function formatChangeSpread({ mean, sd }: Spread, format: (value: number) => string) {
  if (mean === null) return "Not available";
  return sd === null ? formatChange(mean, format) : `${formatChange(mean, format)} ± ${format(sd)}`;
}

function DifferenceTable({ caption, children }: { caption: string; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pr-1 pl-4 text-left font-medium">
              In the simulation
            </th>
            {["Without closure", "With closure", "Difference"].map((label) => (
              <th key={label} scope="col" className={`${cell} font-medium`}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        {children}
      </table>
    </div>
  );
}

interface DifferenceRowProps {
  label: ReactNode;
  note?: string;
  value: Difference;
  /** False if a heading above the row says whether the difference is clear. */
  assessed?: boolean;
  format?: (value: number) => string;
}

function DifferenceRow(props: DifferenceRowProps) {
  const { label, note, value, assessed = true, format = formatWhole } = props;
  return (
    <tr className="border-b border-line last:border-b-0">
      <th scope="row" className={rowHeader}>
        {label}
        {note && <span className="block text-xs font-normal text-ink-muted">{note}</span>}
      </th>
      <td className={`${cell} sm:whitespace-nowrap`}>{formatSpread(value.before, format)}</td>
      <td className={`${cell} sm:whitespace-nowrap`}>{formatSpread(value.after, format)}</td>
      <td className={cell}>
        <span className="font-semibold sm:whitespace-nowrap">
          {formatChangeSpread(value.change, format)}
        </span>
        {assessed && <span className="block text-xs text-ink-muted">{assess(value)}</span>}
      </td>
    </tr>
  );
}

const FIGURES: { key: FigureName; label: string; note?: string }[] = [
  { key: "not_completed", label: "Trips not completed" },
  { key: "travel_s", label: "Travel time per trip, s", note: "Trips completed in both runs" },
  { key: "delay_s", label: "Delay per trip, s", note: "Trips completed in both runs" },
  { key: "distance_m", label: "Distance per trip, m", note: "Trips completed in both runs" },
  {
    key: "travel_with_unfinished_s",
    label: "Travel time with unfinished trips, s",
    note: "Counted up to the end of the run, so at least this long",
  },
  { key: "queue_m", label: "Length of all queues, m", note: "Average at the same time" },
  { key: "standing", label: "Stopped vehicles", note: "Average at the same time" },
];

const OUTCOMES: { key: Outcome; label: string }[] = [
  { key: "finished", label: "Completed" },
  { key: "unfinished", label: "Still driving at the end" },
  { key: "never_entered", label: "Waited to start until the end" },
  { key: "cannot_start", label: "Could not start" },
  { key: "cannot_reach", label: "Could not reach the destination" },
];

export function FiguresPanel({ results }: { results: ScenarioResults }) {
  const { figures } = results;
  return (
    <Panel title="Key figures" aside={<SimulatedLabel />}>
      <DifferenceTable caption="Key figures without and with the closure">
        <tbody>
          {FIGURES.map(({ key, label, note }) => (
            <DifferenceRow key={key} label={label} note={note} value={figures[key]} />
          ))}
        </tbody>
      </DifferenceTable>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
        Average of {results.seeds.length} repetitions ± one standard deviation between them. A
        difference counts as clear if a paired t-test with 95% confidence separates it from
        random variation. With so few repetitions, even a large difference can stay unclear if
        it varies much between them.
      </p>
    </Panel>
  );
}

export function OutcomesPanel({ results, info }: { results: ScenarioResults; info: TwinInfo }) {
  const { outcomes, trips, problems } = results.figures;
  return (
    <Panel title="What happened to the trips" aside={<SimulatedLabel />}>
      <DifferenceTable caption="Outcome of the trips without and with the closure">
        <tbody>
          <DifferenceRow label="Trips that should start" value={trips} />
          {OUTCOMES.map(({ key, label }) => (
            <DifferenceRow key={key} label={label} value={outcomes[key]} />
          ))}
          <DifferenceRow
            label="Stuck vehicles moved on"
            note="Whole run. SUMO moves a vehicle that cannot continue"
            value={problems.teleported}
          />
        </tbody>
      </DifferenceTable>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
        Both runs contain the same trips. Trips have {info.clearing_minutes} minutes after the
        compared time to finish. Averages over completed trips leave out those that failed, so
        read them together with this table.
      </p>
    </Panel>
  );
}

interface RoadChangesProps {
  title: string;
  empty: string;
  note?: string;
  ids: number[];
  results: ScenarioResults;
  roads: Map<number, TwinRoad>;
  hours: number;
  onShow: (id: number) => void;
}

export function RoadChanges(props: RoadChangesProps) {
  const { title, empty, note, ids, results, roads, hours, onShow } = props;
  const changes = new Map(results.segments.map((row) => [row.id, row]));
  const rows = ids.flatMap((id) => {
    const [road, change] = [roads.get(id), changes.get(id)];
    return road && change ? [{ road, change }] : [];
  });
  return (
    <Panel title={title} aside={<SimulatedLabel />}>
      {rows.length === 0 ? (
        <p className="p-4 text-ink-muted">{empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full max-sm:text-xs">
            <caption className="sr-only">{title}, in vehicles per hour</caption>
            <thead>
              <tr className="border-b border-line text-xs text-ink-muted">
                <th scope="col" className="py-2 pr-1 pl-4 text-left font-medium">
                  Vehicles per hour
                </th>
                {["Without", "With", "Difference"].map((label) => (
                  <th key={label} scope="col" className={`${cell} font-medium`}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ road, change }) => (
                <tr key={road.id} className="border-b border-line last:border-b-0">
                  <th scope="row" className={rowHeader}>
                    <button
                      type="button"
                      onClick={() => onShow(road.id)}
                      className="cursor-pointer text-left underline underline-offset-2"
                    >
                      {getRoadLabel(road)}
                    </button>
                    <span className="block text-xs font-normal text-ink-muted">
                      {getClassLabel(road.road_class)}, {Math.round(road.length_m)} m
                    </span>
                  </th>
                  <td className={cell}>{formatWhole(change.vehicles_before / hours)}</td>
                  <td className={cell}>{formatWhole(change.vehicles_after / hours)}</td>
                  <td className={`${cell} font-semibold`}>
                    {formatChangeSpread(
                      {
                        mean: (change.vehicles_after - change.vehicles_before) / hours,
                        sd:
                          change.vehicles_change_sd === null
                            ? null
                            : change.vehicles_change_sd / hours,
                      },
                      formatWhole,
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {note && rows.length > 0 && (
        <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">{note}</p>
      )}
    </Panel>
  );
}

function JunctionGroup({ title, junctions }: { title: string; junctions: JunctionQueue[] }) {
  return (
    <tbody className="border-b border-line last:border-b-0">
      <tr className="border-b border-line bg-page">
        <th scope="rowgroup" colSpan={4} className="px-4 py-1.5 text-left text-xs font-semibold">
          {title}
        </th>
      </tr>
      {junctions.map((junction) => (
        <DifferenceRow
          key={junction.junction_id}
          label={junction.roads.length > 0 ? junction.roads.join(", ") : "Unnamed roads"}
          value={junction}
          assessed={false}
          format={formatDecimal}
        />
      ))}
      {junctions.length === 0 && (
        <tr>
          <td colSpan={4} className="px-4 py-2 text-ink-muted">
            None
          </td>
        </tr>
      )}
    </tbody>
  );
}

export function JunctionsPanel({ results }: { results: ScenarioResults }) {
  const junctions = results.junctions.toSorted(
    (a, b) => (b.change.mean ?? 0) - (a.change.mean ?? 0),
  );
  return (
    <Panel title="Junctions with the largest increase in queues" aside={<SimulatedLabel />}>
      {results.junctions.length === 0 ? (
        <p className="p-4 text-ink-muted">No junction has a longer queue with the closure.</p>
      ) : (
        <DifferenceTable caption="Average queue in metres on all roads that lead to a junction">
          <JunctionGroup
            title="Clear increases"
            junctions={junctions.filter(({ clear }) => clear)}
          />
          <JunctionGroup
            title={describeUnclear(results.seeds.length)}
            junctions={junctions.filter(({ clear }) => !clear)}
          />
        </DifferenceTable>
      )}
      <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
        Average length in metres of the queues on all roads that lead to the junction.
      </p>
    </Panel>
  );
}

export function LimitsPanel({ info }: { info: TwinInfo }) {
  const informed = formatPercent(info.informed_share);
  return (
    <Panel title="Main limits">
      <ul className="list-disc space-y-1.5 py-3 pr-4 pl-8">
        <li>
          All traffic is simulated from assumptions. It is not validated against counts, and
          neither demand level describes measured traffic.
        </li>
        <li>
          <strong>Emergency vehicle access is not modelled.</strong> The results say nothing
          about ambulances, the fire service or evacuation.
        </li>
        <li>
          {informed} of the drivers know of the closure and avoid it. The others notice it
          shortly before the closed road and then look for another way.
        </li>
        <li>
          <strong>Narrow roads may carry more traffic here than they could in reality.</strong>{" "}
          Road widths and most numbers of lanes are assumed. Vehicles that meet on a narrow road
          do not slow each other down, and parked vehicles and people on side streets are
          missing.
        </li>
        <li>
          Nobody changes to another time, destination or means of transport, and there are no
          traffic police, diversions or changed signals.
        </li>
        <li>
          Traffic outside the study area is missing, so detours over the bypass do not appear.
        </li>
        <li>The results must not be used to plan or approve a road closure.</li>
      </ul>
    </Panel>
  );
}
