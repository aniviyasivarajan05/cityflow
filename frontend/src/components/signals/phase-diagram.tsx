import { Panel } from "@/components/panel";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import {
  describeGreen,
  describePhases,
  formatSeconds,
  getCycleBars,
  PLAN_LABELS,
  type PlanKind,
  type PlanTiming,
  type SignalJunction,
} from "@/lib/signals";

const COLORS = ["bg-route-1", "bg-route-2", "bg-success"];
const TICK_SECONDS = 30;

interface PhaseDiagramProps {
  junction: SignalJunction;
  timings: PlanTiming[];
  needDetectors: PlanKind[];
  amber: number;
  allRed: number;
}

/** Bars of one cycle for each plan on a common scale, with the same times as text. */
export function PhaseDiagram(props: PhaseDiagramProps) {
  const { junction, timings, needDetectors, amber, allRed } = props;
  const change = amber + allRed;
  const rows = timings.map((timing) => {
    const bars = getCycleBars(timing, change);
    const last = bars[bars.length - 1];
    return { timing, bars, total: last.start + last.seconds + change };
  });
  const longest = Math.max(...rows.map(({ total }) => total), TICK_SECONDS);
  const share = (seconds: number) => `${(100 * seconds) / longest}%`;
  const ticks = Array.from(
    { length: Math.floor(longest / TICK_SECONDS) + 1 },
    (_, index) => index * TICK_SECONDS,
  );
  return (
    <Panel title="Phases and green times" aside={<SimulatedLabel />}>
      <div className="p-4">
        <p className="mb-2 font-medium">Roads with green in each phase</p>
        <ul className="space-y-1">
          {Array.from({ length: junction.phases }, (_, phase) => (
            <li key={phase} className="flex items-start gap-2">
              <span
                className={`mt-0.5 flex h-5 w-7 shrink-0 items-center justify-center rounded-sm text-xs font-semibold text-white ${COLORS[phase % COLORS.length]}`}
              >
                {phase + 1}
              </span>
              <span>
                {junction.approaches
                  .filter(({ phases }) => phases.includes(phase))
                  .map(({ name, side }) => `${name} from the ${side}`)
                  .join("; ")}
              </span>
            </li>
          ))}
        </ul>
      </div>
      <ul className="border-t border-line">
        {rows.map(({ timing, bars, total }) => (
          <li key={timing.plan} className="border-b border-line px-4 py-3">
            <p className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="font-semibold">{PLAN_LABELS[timing.plan]}</span>
              <span className="text-xs text-ink-muted">
                {timing.cycle === null
                  ? `Average cycle ${formatSeconds(total)}, varies with the traffic`
                  : `Cycle ${timing.cycle} s, always the same`}
                {needDetectors.includes(timing.plan) ? ". Needs detectors" : ". No detectors"}
              </span>
            </p>
            <div aria-hidden="true" className="relative mt-1.5 h-7 bg-page">
              {bars.map(({ phase, start, seconds }) => (
                <div key={phase}>
                  <div
                    className={`absolute inset-y-0 flex items-center justify-center overflow-hidden text-xs font-semibold text-white ${COLORS[phase % COLORS.length]}`}
                    style={{ left: share(start), width: share(seconds) }}
                  >
                    {phase + 1}
                  </div>
                  <div
                    className="absolute inset-y-0 bg-[repeating-linear-gradient(135deg,var(--color-ink-muted)_0_2px,var(--color-white)_2px_5px)]"
                    style={{ left: share(start + seconds), width: share(change) }}
                  />
                </div>
              ))}
            </div>
            <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-0.5 text-xs">
              {timing.greens.map((green, phase) => (
                <div key={phase} className="flex gap-1">
                  <dt className="text-ink-muted">Phase {phase + 1}:</dt>
                  <dd>{describeGreen(green)}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
      <div className="px-4 pt-1">
        <div aria-hidden="true" className="relative h-4 text-xs text-ink-muted">
          {ticks.map((tick) => (
            <span
              key={tick}
              className={`absolute ${tick === 0 ? "" : "-translate-x-1/2"} ${tick > 0.95 * longest ? "hidden" : ""}`}
              style={{ left: share(tick) }}
            >
              {tick} s
            </span>
          ))}
        </div>
      </div>
      <p className="px-4 pt-1 pb-3 text-xs text-ink-muted">
        Coloured: green time of a phase. Striped: {amber} seconds of amber and {allRed} seconds of
        all red between phases. Plans that react to traffic show their average greens; a phase of
        the max-pressure plan can also be skipped or repeated. The greens shown are from the
        simulated hour, and real timings are unknown.{" "}
        {junction.approaches.some(({ phases }) => phases.length > 1) &&
          junction.approaches
            .filter(({ phases }) => phases.length > 1)
            .map(({ name, phases }) => `${name}: ${describePhases(phases)}. `)}
      </p>
    </Panel>
  );
}
