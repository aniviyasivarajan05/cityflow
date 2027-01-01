import { CircleHelp, TrendingDown, TrendingUp } from "lucide-react";
import type { ReactNode } from "react";
import { Panel } from "@/components/panel";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import { formatChange, formatWhole, type Difference } from "@/lib/digital-twin";
import { formatDecimal } from "@/lib/format";
import {
  describeUnclear,
  describeVerdict,
  PLAN_LABELS,
  REFERENCE_LABELS,
  summarisePlans,
  type ApproachFigure,
  type AreaFigure,
  type PlanKind,
  type PlanResult,
  type Scope,
  type SignalJunction,
  type Verdict,
} from "@/lib/signals";
import { formatSpread } from "@/lib/simulation";

const cell = "px-1.5 py-1.5 text-right align-top sm:px-2 last:pr-4";
const head = `${cell} font-medium`;
const rowHeader = "py-1.5 pr-1 pl-4 text-left align-top font-medium";
const note = "border-t border-line px-4 py-2 text-xs text-ink-muted";

const formatTwo = (value: number) =>
  value.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

type Format = (value: number) => string;

/** The change with its spread, and whether chance could explain it. */
export function Change({ value, format }: { value: Difference; format: Format }) {
  const { change, clear, seeds } = value;
  if (change.mean === null) return <>Not available</>;
  const spread = change.sd === null ? "" : ` ± ${format(change.sd)}`;
  const words = clear
    ? change.mean > 0
      ? "Clear increase"
      : "Clear decrease"
    : change.mean === 0 && !change.sd
      ? "No difference"
      : describeUnclear(seeds);
  return (
    <>
      <span className="font-semibold sm:whitespace-nowrap">
        {formatChange(change.mean, format)}
        {spread}
      </span>
      <span className="block text-xs text-ink-muted">{words}</span>
    </>
  );
}

const ICONS = { better: TrendingDown, worse: TrendingUp, not_clear: CircleHelp };
const ICON_COLORS: Record<Verdict, string> = {
  better: "text-success",
  worse: "text-danger",
  not_clear: "text-ink-muted",
};

export function VerdictLabel({ plan }: { plan: Pick<PlanResult, "verdict" | "area"> }) {
  const Icon = ICONS[plan.verdict];
  return (
    <span className="inline-flex items-start gap-1.5 text-left">
      <Icon
        aria-hidden="true"
        className={`mt-0.5 size-4 shrink-0 ${ICON_COLORS[plan.verdict]}`}
        strokeWidth={1.5}
      />
      {describeVerdict(plan)}
    </span>
  );
}

interface PlansPanelProps {
  plans: PlanResult[];
  scope: Scope;
  needDetectors: PlanKind[];
}

export function PlansPanel({ plans, scope, needDetectors }: PlansPanelProps) {
  const [first] = plans;
  const { before } = first.area.travel_with_unfinished_s;
  // A shorter travel time must not hide queues that moved to another road.
  const moved = plans
    .filter(({ verdict }) => verdict === "better")
    .map(({ plan, longer_queues }) => ({
      plan,
      count: longer_queues.filter(({ clear }) => clear).length,
    }))
    .filter(({ count }) => count > 0);
  return (
    <Panel title="Plan comparison" aside={<SimulatedLabel />}>
      <p className="px-4 pt-3 font-medium">{summarisePlans(plans, scope)}</p>
      {moved.map(({ plan, count }) => (
        <p key={plan} className="px-4 pt-1">
          {PLAN_LABELS[plan]}: queues became clearly longer at {count}{" "}
          {count === 1 ? "junction" : "junctions"}, listed under Effect on the whole area.
        </p>
      ))}
      <div className="mt-2 overflow-x-auto">
        <table className="w-full max-sm:text-xs">
          <caption className="sr-only">
            Average travel time of all trips in the study area by plan, in seconds
          </caption>
          <thead>
            <tr className="border-b border-line text-xs text-ink-muted">
              <th scope="col" className="py-2 pr-1 pl-4 text-left font-medium">
                Plan
              </th>
              <th scope="col" className={head}>
                Travel time, s
              </th>
              <th scope="col" className={head}>
                Difference
              </th>
              <th scope="col" className={`${head} max-sm:hidden`}>
                Travel time in the area
              </th>
            </tr>
          </thead>
          <tbody>
            <tr className="border-b border-line">
              <th scope="row" className={rowHeader}>
                {REFERENCE_LABELS[scope]}
                <span className="block text-xs font-normal text-ink-muted">
                  {scope === "mapped" ? "Reference. Needs detectors" : "Reference, as it is now"}
                </span>
              </th>
              <td className={`${cell} sm:whitespace-nowrap`}>{formatSpread(before)}</td>
              <td className={cell}>Reference</td>
              <td className={`${cell} max-sm:hidden`}>Reference</td>
            </tr>
            {plans.map((plan) => (
              <tr key={plan.plan} className="border-b border-line last:border-b-0">
                <th scope="row" className={rowHeader}>
                  {PLAN_LABELS[plan.plan]}
                  <span className="block text-xs font-normal text-ink-muted">
                    {needDetectors.includes(plan.plan) ? "Needs detectors" : "No detectors"}
                  </span>
                </th>
                <td className={`${cell} sm:whitespace-nowrap`}>
                  {formatSpread(plan.area.travel_with_unfinished_s.after)}
                </td>
                <td className={cell}>
                  <Change value={plan.area.travel_with_unfinished_s} format={formatDecimal} />
                </td>
                <td className={`${cell} max-sm:hidden`}>
                  <VerdictLabel plan={plan} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={note}>
        Average time of all trips in the whole study area, not only at the signals. Every plan has
        the same trips. Averages of {first.area.travel_with_unfinished_s.seeds} repetitions ± one
        standard deviation between them. A difference is clear if a paired t-test with 95%
        confidence separates it from chance. With many comparisons, a few can still look clear by
        chance. Earlier checks showed that chance alone can shift the average travel time by 10 to
        20 seconds, so treat differences of this size with care.
      </p>
    </Panel>
  );
}

const APPROACH_ROWS: { key: ApproachFigure; label: string; format: Format }[] = [
  { key: "wait_s", label: "Average wait, s", format: formatDecimal },
  { key: "longest_wait_s", label: "Longest wait, s", format: formatWhole },
  { key: "queue", label: "Average queue, vehicles", format: formatDecimal },
  { key: "longest_queue", label: "Longest queue, vehicles", format: formatWhole },
  { key: "stops", label: "Stops per vehicle", format: formatTwo },
  { key: "vehicles", label: "Vehicles in the hour", format: formatWhole },
];

interface DifferenceTableProps {
  caption: string;
  reference: string;
  plan: PlanKind;
  children: ReactNode;
}

function DifferenceTable({ caption, reference, plan, children }: DifferenceTableProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pr-1 pl-4 text-left font-medium">
              In the simulation
            </th>
            {[reference, PLAN_LABELS[plan], "Difference"].map((label) => (
              <th key={label} scope="col" className={head}>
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

interface RowProps {
  label: string;
  detail?: string;
  value: Difference;
  format: Format;
}

function Row({ label, detail, value, format }: RowProps) {
  return (
    <tr className="border-b border-line last:border-b-0">
      <th scope="row" className={rowHeader}>
        {label}
        {detail && <span className="block text-xs font-normal text-ink-muted">{detail}</span>}
      </th>
      <td className={`${cell} sm:whitespace-nowrap`}>{formatSpread(value.before, format)}</td>
      <td className={`${cell} sm:whitespace-nowrap`}>{formatSpread(value.after, format)}</td>
      <td className={cell}>
        <Change value={value} format={format} />
      </td>
    </tr>
  );
}

interface ResultProps {
  plan: PlanResult;
  scope: Scope;
}

export function ApproachesPanel({
  plan,
  scope,
  junction,
  reach,
}: ResultProps & { junction: SignalJunction; reach: number }) {
  const rows = plan.approaches.filter((row) => row.junction === junction.key);
  return (
    <Panel title="Results by approach" aside={<SimulatedLabel />}>
      <p className="px-4 pt-3">
        {junction.name}: {PLAN_LABELS[plan.plan].toLowerCase()} compared with{" "}
        {REFERENCE_LABELS[scope].toLowerCase()}
      </p>
      {rows.length === 0 ? (
        <p className="p-4 text-ink-muted">There are no results for this junction.</p>
      ) : (
        <DifferenceTable
          caption={`Results of each approach at ${junction.name}`}
          reference={REFERENCE_LABELS[scope]}
          plan={plan.plan}
        >
          {junction.approaches.map(({ approach, name, side, lanes }) => {
            const row = rows.find((found) => found.approach === approach);
            return row ? (
              <tbody key={approach} className="border-b border-line last:border-b-0">
                <tr className="border-b border-line bg-page">
                  <th scope="rowgroup" colSpan={4} className="px-4 py-1.5 text-left">
                    {name} from the {side}
                    <span className="ml-2 text-xs font-normal text-ink-muted">
                      {lanes} {lanes === 1 ? "lane" : "lanes"}
                    </span>
                  </th>
                </tr>
                {APPROACH_ROWS.map(({ key, label, format }) => (
                  <Row key={key} label={label} value={row[key]} format={format} />
                ))}
              </tbody>
            ) : null;
          })}
        </DifferenceTable>
      )}
      <p className={note}>
        Within {reach} m before the stop line. Waiting is all time in which a vehicle stood there,
        without stops at a bus stop or at the kerb. The longest wait is that of a single vehicle.
      </p>
    </Panel>
  );
}

const AREA_ROWS: { key: AreaFigure; label: string; detail?: string }[] = [
  { key: "travel_with_unfinished_s", label: "Travel time of all trips, s" },
  { key: "travel_s", label: "Travel time, s", detail: "Trips completed in both runs" },
  { key: "delay_s", label: "Delay per trip, s", detail: "Trips completed in both runs" },
  { key: "distance_m", label: "Distance per trip, m", detail: "Trips completed in both runs" },
  { key: "queue_m", label: "Length of all queues, m", detail: "Average at the same time" },
  { key: "not_completed", label: "Trips not completed" },
  { key: "teleported", label: "Stuck vehicles moved on", detail: "Whole run" },
  { key: "gridlock_minutes", label: "Longest gridlock, minutes" },
];

export function AreaPanel({ plan, scope }: ResultProps) {
  const longer = plan.longer_queues.filter(({ clear }) => clear);
  return (
    <Panel title="Effect on the whole area" aside={<SimulatedLabel />}>
      <p className="px-4 pt-3">
        {PLAN_LABELS[plan.plan]} at all {scope} signals together. <VerdictLabel plan={plan} />
      </p>
      <DifferenceTable
        caption="Figures of the whole study area"
        reference={REFERENCE_LABELS[scope]}
        plan={plan.plan}
      >
        <tbody>
          {AREA_ROWS.map(({ key, label, detail }) => (
            <Row
              key={key}
              label={label}
              detail={detail}
              value={plan.area[key]}
              format={key === "not_completed" || key.endsWith("_m") ? formatWhole : formatDecimal}
            />
          ))}
        </tbody>
      </DifferenceTable>
      <div className="border-t border-line px-4 py-3">
        <h3 className="font-medium">Junctions where queues became clearly longer</h3>
        {longer.length === 0 ? (
          <p className="mt-1 text-ink-muted">None in the study area.</p>
        ) : (
          <ul className="mt-1 space-y-1">
            {longer.map(({ junction_id, roads, change }) => (
              <li key={junction_id} className="flex justify-between gap-3">
                <span>{roads.length > 0 ? roads.join(", ") : "Unnamed roads"}</span>
                <span className="shrink-0 font-semibold">
                  {change.mean === null ? "" : `${formatChange(change.mean, formatDecimal)} m`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}
