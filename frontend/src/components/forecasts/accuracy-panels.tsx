import { QueryContent } from "@/components/analytics/query-content";
import { Panel } from "@/components/panel";
import {
  formatHorizon,
  type Accuracy,
  type ModelAccuracy,
  type SegmentAccuracy,
} from "@/lib/forecasts";
import { formatDecimal, formatNumber, formatPercent } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";

const cell = "pl-2 text-right last:pr-4 sm:pl-4";

function ErrorTable({
  title,
  segment,
  intervalLevel,
}: {
  title: string;
  segment: SegmentAccuracy;
  intervalLevel: number;
}) {
  const shown = segment.models.filter(({ role }) => role !== "alternative");
  const highest = Math.max(
    ...shown.flatMap(({ horizons }) => horizons.map(({ mae_kmh }) => mae_kmh)),
  );
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <caption className="sr-only">{title}, average error in km/h</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pl-4 text-left font-medium">
              Average error (km/h)
            </th>
            {segment.selected.map(({ horizon_minutes }) => (
              <th
                key={horizon_minutes}
                scope="col"
                className={`${cell} font-medium whitespace-nowrap`}
              >
                {formatHorizon(horizon_minutes)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map(({ name, label, role, horizons }) => (
            <tr
              key={name}
              className={`border-b border-line ${role === "selected" ? "bg-page font-semibold" : ""}`}
            >
              <th scope="row" className="py-2 pl-4 text-left font-medium">
                {role === "selected" ? `${label} (selected)` : label}
              </th>
              {horizons.map(({ horizon_minutes, mae_kmh }) => (
                <td key={horizon_minutes} className={cell}>
                  {formatDecimal(mae_kmh)}
                  <span
                    aria-hidden="true"
                    className={`mt-1 ml-auto block h-1 rounded-xs ${role === "selected" ? "bg-data-speed" : "bg-ink-muted opacity-50"}`}
                    // Every column has the same length for the same error.
                    style={{ width: `${(3.25 * mae_kmh) / highest}rem` }}
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        <tbody className="text-xs">
          <tr className="border-b border-line">
            <th scope="row" className="py-2 pl-4 text-left font-medium">
              Lower than the best baseline by (95% confidence interval)
            </th>
            {segment.selected.map((row) => (
              <td key={row.horizon_minutes} className={cell}>
                {formatDecimal(row.improvement_percent)}%
                <span className="block whitespace-nowrap text-ink-muted">
                  {row.improvement_interval.map(Math.round).join("–")}%
                </span>
              </td>
            ))}
          </tr>
          <tr>
            <th scope="row" className="py-2 pl-4 text-left font-medium">
              Speeds inside the {formatPercent(intervalLevel)} interval
            </th>
            {segment.selected.map(({ horizon_minutes, coverage }) => (
              <td key={horizon_minutes} className={cell}>
                {formatPercent(coverage)}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

const findSelected = ({ models }: SegmentAccuracy) =>
  models.find(({ role }) => role === "selected");
const getErrors = (model: ModelAccuracy) => model.horizons.map(({ mae_kmh }) => mae_kmh);
const getRange = (values: number[], show: (value: number) => string) =>
  `${show(Math.min(...values))} to ${show(Math.max(...values))}`;

/** The figures come from the results. The wording was written for the current model. */
function Weaknesses({ accuracy }: { accuracy: Accuracy }) {
  const { all, congested, sensor_errors, interval_level } = accuracy;
  const [overall, slow] = [findSelected(all), findSelected(congested)];
  const longest = congested.selected.at(-1);
  const spread = sensor_errors.toSorted((a, b) => b.highest_kmh - a.highest_kmh)[0];
  if (!overall || !slow || !longest || !spread) return null;

  const normal = getErrors(overall);
  const ratios = getErrors(slow).map((error, index) => error / normal[index]);
  const [low, high] = longest.improvement_interval.map(Math.round);
  const baseline = all.models.find(({ name }) => name === longest.baseline)?.label;
  const closest = all.models
    .filter(({ role }) => role === "alternative")
    .map((model) => ({
      label: model.label,
      gap: Math.max(
        ...getErrors(model).map((error, index) => Math.abs(error - normal[index])),
      ),
    }))
    .toSorted((a, b) => a.gap - b.gap)[0];

  return (
    <div className="border-t border-line px-4 py-3">
      <h3 className="font-semibold">Where the forecasts are weak</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>
          In congestion, errors are {getRange(ratios, formatNumber)} times as large as
          overall. The model expects the usual course of traffic and notices unusual
          congestion late.
        </li>
        <li>
          The {formatPercent(interval_level)} intervals are too narrow in congestion.
          They contain only{" "}
          {getRange(
            congested.selected.map(({ coverage }) => coverage),
            formatPercent,
          )}{" "}
          of the speeds.
        </li>
        <li>
          For congestion {longest.horizon_minutes} minutes ahead, the model is only{" "}
          {formatNumber(longest.improvement_percent)}% better than the baseline “
          {baseline}” (95% confidence interval {low} to {high}%).
        </li>
        <li>
          Accuracy differs between sensors. At {spread.horizon_minutes} minutes the
          average error is {formatDecimal(spread.median_kmh)} km/h at a typical sensor
          and {formatDecimal(spread.highest_kmh)} km/h at sensor{" "}
          {spread.highest_sensor_id}.
        </li>
        {closest && closest.gap < 0.05 && (
          <li>
            {closest.label} is practically as accurate. Its overall error differs by
            less than 0.05 km/h at every horizon.
          </li>
        )}
      </ul>
    </div>
  );
}

interface AccuracyPanelProps {
  result: QueryResult<Accuracy>;
  congestionRatio?: number;
}

export function AccuracyPanel({ result, congestionRatio }: AccuracyPanelProps) {
  return (
    <Panel
      title="Accuracy over the whole test period"
      aside={
        <p className="text-xs text-ink-muted">
          Smaller errors are better. The two tables use different bar scales.
        </p>
      }
    >
      <QueryContent
        result={result}
        subject="accuracy results"
        skeletonClass="m-4 h-96"
      >
        {(accuracy) => (
          <>
            <div className="grid gap-px bg-line xl:grid-cols-2">
              {(
                [
                  ["All conditions", accuracy.all, "Every test forecast"],
                  [
                    "Congested periods",
                    accuracy.congested,
                    `Observed speed below ${congestionRatio === undefined ? "the congestion limit" : `${formatPercent(congestionRatio)} of free flow`}`,
                  ],
                ] as const
              ).map(([title, segment, note]) => (
                <div key={title} className="min-w-0 bg-white">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4 px-4 pt-3">
                    <h3 className="font-semibold">{title}</h3>
                    <p className="text-xs text-ink-muted">{note}</p>
                  </div>
                  <ErrorTable
                    title={title}
                    segment={segment}
                    intervalLevel={accuracy.interval_level}
                  />
                </div>
              ))}
            </div>
            <Weaknesses accuracy={accuracy} />
          </>
        )}
      </QueryContent>
    </Panel>
  );
}
