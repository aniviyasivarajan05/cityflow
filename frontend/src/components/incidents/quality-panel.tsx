import { Panel } from "@/components/panel";
import type { SourceInfo } from "@/lib/alerts";
import { formatDecimal, formatPercent } from "@/lib/format";

const round = (share: number) => formatPercent(Math.round(share * 100) / 100);

/** What is known about the quality of the alerts, and what is not. */
export function QualityPanel({ info }: { info: SourceInfo }) {
  const { historical, simulated } = info;
  return (
    <Panel title="How reliable the alerts are">
      <ul className="list-disc space-y-1 py-3 pr-4 pl-9">
        {historical && (
          <>
            <li>
              The data has no list of real incidents. The detection was therefore tested with{" "}
              {historical.artificial_events.toLocaleString("en")} artificial slowdowns in copies
              of the test period. It found {round(historical.by_size.small)} of the small,{" "}
              {round(historical.by_size.medium)} of the medium and{" "}
              {round(historical.by_size.large)} of the large ones, typically{" "}
              {historical.median_delay_minutes} minutes after their start.
            </li>
            <li>
              Artificial slowdowns are simpler than real incidents, so these shares do not apply
              to real ones.
            </li>
            <li>
              Without artificial slowdowns, there is about one alert per sensor every{" "}
              {Math.round(1 / historical.alerts_per_sensor_day)} days. They can be real unusual
              traffic, so the share of correct alerts is unknown.
            </li>
            <li>
              Normal speeds come from January to early May 2017 only. Each alert uses only
              readings up to the time at which it was noticed. Its end and length were added
              afterwards.
            </li>
          </>
        )}
        {simulated && (
          <>
            <li>
              The simulated days contain {simulated.incidents} incidents with a known place and
              time. The detection found {simulated.found} and missed {simulated.missed}.{" "}
              {simulated.false_alerts} other alerts belong to no incident.
            </li>
            <li>
              Normal speeds come from {simulated.normal_days} simulated days without incidents,
              which are not shown here.
            </li>
            <li>
              Nothing was measured. The results say nothing about how well incidents on real
              roads would be found.
            </li>
          </>
        )}
        <li>
          An alert shows unusual traffic or a sensor fault. It does not show what happened.
        </li>
      </ul>
      {historical && (
        <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
          {formatDecimal(historical.alerts_per_sensor_day * 100)} alerts per 100 sensors and day,
          before neighbouring sensors are grouped.
        </p>
      )}
    </Panel>
  );
}
