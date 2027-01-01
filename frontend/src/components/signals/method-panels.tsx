import { Panel } from "@/components/panel";
import { ExternalLink } from "@/components/external-link";
import { SignalMark } from "@/components/signals/signal-map";
import { formatLongDate, formatNumber } from "@/lib/format";
import {
  KIND_LABELS,
  KIND_NOTES,
  PLAN_LABELS,
  type PlanKind,
  type Rule,
  type SignalCase,
  type SignalJunction,
  type SignalOverview,
} from "@/lib/signals";
import { formatValue } from "@/lib/simulation";

export function UseNotice() {
  return (
    <section
      aria-label="Limits of use"
      className="rounded-md border border-line border-l-4 border-l-warning bg-white px-4 py-3"
    >
      <p className="font-semibold">These results must not be used to set real signals.</p>
      <p className="mt-1 text-ink-muted">
        The real signal timings in Thrissur are unknown. Emergency vehicles and coordinated
        signals are not modelled, and traffic police are missing.
      </p>
    </section>
  );
}

interface JunctionsPanelProps {
  overview: SignalOverview;
  selected: string;
  onSelect: (key: string) => void;
}

export function JunctionsPanel({ overview, selected, onSelect }: JunctionsPanelProps) {
  const { junctions, inventory } = overview;
  const guessed = inventory.signals.filter(({ kind }) => kind === "guessed");
  const mapped = inventory.signals.filter(({ kind }) => kind === "mapped");
  const junction = junctions.find(({ key }) => key === selected)!;
  return (
    <Panel title="Compared junctions">
      <ul>
        {junctions.map(({ key, name, kind }, index) => (
          <li key={key} className="border-b border-line">
            <button
              type="button"
              aria-pressed={key === selected}
              onClick={() => onSelect(key)}
              className="flex w-full cursor-pointer items-center gap-3 px-4 py-2 text-left -outline-offset-2 hover:bg-page aria-pressed:bg-page"
            >
              <SignalMark kind={kind} text={String(index + 1)} />
              <span>
                <span className="block font-medium">{name}</span>
                <span className="block text-xs text-ink-muted">{KIND_LABELS[kind]}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <JunctionDetails junction={junction} peak={overview.cases[0]} />
      <div className="border-t border-line px-4 py-3 text-xs text-ink-muted">
        <h3 className="font-semibold text-ink">All signals in the study area</h3>
        <p className="mt-1">
          {mapped.length} mapped in OpenStreetMap. {guessed.length} guessed by the network tool and
          not compared
          {guessed.length > 0 && `: ${guessed.map(({ roads }) => roads.join(" and ")).join("; ")}`}
          . Another {inventory.crossings} places hold up traffic where people cross, of which{" "}
          {inventory.mapped_crossings} crossings are mapped. They are no road signals. The timing
          of every signal is unknown.
        </p>
      </div>
    </Panel>
  );
}

function JunctionDetails({ junction, peak }: { junction: SignalJunction; peak: SignalCase }) {
  return (
    <div className="px-4 py-3">
      <p className="font-medium">
        {junction.name}: {KIND_LABELS[junction.kind].toLowerCase()}
      </p>
      <p className="mt-1 text-ink-muted">{KIND_NOTES[junction.kind]}</p>
      <p className="mt-1">{junction.reason}</p>
      <p className="mt-2 text-xs text-ink-muted">Simulated vehicles an hour, {peak.start} to {peak.end}</p>
      <ul>
        {junction.approaches.map(({ approach, name, side, peak_vehicles }) => (
          <li key={approach} className="flex justify-between gap-3">
            <span>
              {name} from the {side}
            </span>
            <span className="font-semibold">{formatNumber(peak_vehicles)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

const PLANS: { key: PlanKind; text: string }[] = [
  {
    key: "default",
    text: "The plan that the network tool wrote for the simulation. A green ends when no vehicle follows. It is a guess and not a plan from the road.",
  },
  {
    key: "fixed",
    text: "Always the same greens, calculated with Webster’s method from simulated traffic. It works without detectors, but does not notice other traffic.",
  },
  {
    key: "actuated",
    text: "Green lasts while vehicles follow each other, up to a limit from the fixed plan. It needs detectors before each stop line.",
  },
  {
    key: "max_pressure",
    text: "Green goes to the directions with the longest queues, minus the queues beyond the junction. It needs detectors that count queues before and beyond the junction, such as cameras.",
  },
];

function RuleList({ rules, label }: { rules: Rule[]; label: string }) {
  return (
    <ul aria-label={label}>
      {rules.map((rule) => (
        <li key={rule.key} className="border-t border-line px-4 py-2">
          <p className="flex justify-between gap-3">
            <span className="font-medium">{rule.label}</span>
            <span className="text-right">
              {formatValue(rule.value)} {typeof rule.value === "object" ? "" : rule.unit}
            </span>
          </p>
          <p className="text-xs text-ink-muted">{rule.source}</p>
        </li>
      ))}
    </ul>
  );
}

export function RulesPanel({ overview }: { overview: SignalOverview }) {
  return (
    <Panel title="Safety rules of every plan">
      <p className="px-4 py-3">
        All plans keep the same rules, so none gains time at the cost of safety. Conflicting
        directions never have green together. Every phase is long enough for people to cross the
        roads that have red.
      </p>
      <RuleList rules={overview.rules} label="Safety rules" />
      <details className="border-t border-line">
        <summary className="cursor-pointer px-4 py-2 font-medium -outline-offset-2">
          Values for the calculation of the plans
        </summary>
        <RuleList rules={overview.design} label="Values for the calculation" />
      </details>
    </Panel>
  );
}

export function MethodPanel({ overview }: { overview: SignalOverview }) {
  const { tuning_seeds, comparison_seeds } = overview;
  return (
    <Panel title="Plans and method">
      <dl>
        {PLANS.map(({ key, text }) => (
          <div key={key} className="border-b border-line px-4 py-2">
            <dt className="font-medium">{PLAN_LABELS[key]}</dt>
            <dd className="text-ink-muted">{text}</dd>
          </div>
        ))}
      </dl>
      <p className="px-4 py-3">
        The plans were calculated with repetitions {tuning_seeds.join(", ")} and compared with the
        other repetitions {comparison_seeds.join(", ")}. A plan changes at all junctions of a group
        together, so its effect on the area cannot be split between them.
      </p>
    </Panel>
  );
}

export function SignalFooter({ overview }: { overview: SignalOverview }) {
  return (
    <footer className="text-xs text-ink-muted">
      <p>
        Signals and roads:{" "}
        <ExternalLink href="https://www.openstreetmap.org/copyright">
          © OpenStreetMap contributors
        </ExternalLink>
        , available under the{" "}
        <ExternalLink href="https://opendatacommons.org/licenses/odbl/1-0/">
          Open Database Licence
        </ExternalLink>
        . Map: <ExternalLink href="https://openfreemap.org">OpenFreeMap</ExternalLink>, ©{" "}
        <ExternalLink href="https://www.openmaptiles.org/">OpenMapTiles</ExternalLink>. Simulated
        with <ExternalLink href="https://eclipse.dev/sumo/">{overview.program}</ExternalLink> on{" "}
        {formatLongDate(overview.generated_at, "Asia/Kolkata")}. Identifier of the comparison:{" "}
        {overview.version}.
      </p>
    </footer>
  );
}
