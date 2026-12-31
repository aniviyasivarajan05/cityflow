"use client";

import { useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Choice } from "@/components/choice";
import { Panel } from "@/components/panel";
import {
  formatHorizon,
  type LevelAccuracy,
  type LevelScores,
} from "@/lib/forecasts";
import { formatDecimal } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";

const cell = "px-1.5 py-1.5 text-right sm:px-3 last:pr-4";
const showShare = (share: number | null) =>
  share === null ? "None" : `${formatDecimal(share * 100)}%`;

type Horizon = LevelAccuracy["horizons"][number];

function RecallTable({ levels, row }: { levels: LevelAccuracy["levels"]; row: Horizon }) {
  const columns: { label: string; get: (scores: LevelScores) => number | null }[] = [
    ...levels.map(({ key, label }) => ({
      label,
      get: ({ recall }: LevelScores) => recall[key],
    })),
    { label: "Average", get: ({ average_recall }) => average_recall },
  ];
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="sr-only">Share of each observed level that was forecast</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pl-4 text-left font-medium">
              Found of each level
            </th>
            {columns.map(({ label }) => (
              <th key={label} scope="col" className={`${cell} font-medium`}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[
            { label: "Model", scores: row.model },
            { label: `${row.baseline.label} (baseline)`, scores: row.baseline },
          ].map(({ label, scores }, index) => (
            <tr
              key={label}
              className={`border-b border-line ${index === 0 ? "bg-page font-semibold" : ""}`}
            >
              <th scope="row" className="py-1.5 pl-4 text-left font-medium">
                {label}
              </th>
              {columns.map((column) => (
                <td key={column.label} className={cell}>
                  {showShare(column.get(scores))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Each row adds up to 100%, so rare levels can be compared with common ones. */
function ConfusionMatrix({ levels, row }: { levels: LevelAccuracy["levels"]; row: Horizon }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="px-4 pt-3 text-left font-semibold">
          Observed against forecast levels of the model
        </caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pl-4 text-left font-medium">
              Observed
            </th>
            {levels.map(({ key, label }) => (
              <th key={key} scope="col" className={`${cell} font-medium`}>
                <span className="block font-normal max-sm:sr-only">Forecast</span> {label}
              </th>
            ))}
            <th scope="col" className={`${cell} font-medium`}>
              Readings
            </th>
          </tr>
        </thead>
        <tbody>
          {levels.map(({ key, label }, observed) => {
            const counts = row.model.matrix[observed];
            const total = counts.reduce((sum, count) => sum + count, 0);
            return (
              <tr key={key} className="border-b border-line last:border-b-0">
                <th scope="row" className="py-1.5 pl-4 text-left font-medium">
                  {label}
                </th>
                {counts.map((count, forecast) => (
                  <td
                    key={levels[forecast].key}
                    className={`${cell} ${forecast === observed ? "bg-page font-semibold underline decoration-dotted underline-offset-4" : ""}`}
                  >
                    {showShare(total ? count / total : null)}
                  </td>
                ))}
                <td className={`${cell} text-ink-muted`}>{total.toLocaleString("en")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Conclusion({ row }: { row: Horizon }) {
  const [low, high] = row.average_recall_difference.map((value) => 100 * value);
  const { model, baseline } = row;
  const severe = [model.recall.severe, baseline.recall.severe];
  return (
    <ul className="list-disc space-y-1 border-t border-line py-3 pr-4 pl-9">
      <li>
        The average of the model is {formatDecimal(low)} to {formatDecimal(high)} percentage
        points above the baseline (95% confidence interval).
        {low <= 0 && " This difference is not clear."}
      </li>
      {severe[0] !== null && severe[1] !== null && severe[0] < severe[1] && (
        <li>The model finds fewer severe readings than the baseline here.</li>
      )}
      <li>
        Of all readings below the congestion limit, the model finds{" "}
        {showShare(model.congestion_recall)}, and {showShare(model.congestion_precision)} of
        its congestion forecasts are right. For the baseline these are{" "}
        {showShare(baseline.congestion_recall)} and{" "}
        {showShare(baseline.congestion_precision)}.
      </li>
    </ul>
  );
}

export function LevelsPanel({ result }: { result: QueryResult<LevelAccuracy> }) {
  const [chosen, setChosen] = useState<string | null>(null);
  return (
    <Panel
      title="Forecasts of congestion levels"
      aside={<p className="text-xs text-ink-muted">Whole test period, same forecasts</p>}
    >
      <QueryContent
        result={result}
        subject="results by congestion level"
        skeletonClass="m-4 h-72"
        isEmpty={({ horizons }) => horizons.length === 0}
        emptyText="No results by congestion level are stored."
      >
        {({ levels, horizons }) => {
          const row =
            horizons.find(({ horizon_minutes }) => String(horizon_minutes) === chosen) ??
            horizons[0];
          return (
            <>
              <div className="max-w-md px-4 py-3">
                <Choice
                  label="Horizon of the results"
                  options={horizons.map(({ horizon_minutes }) => ({
                    key: String(horizon_minutes),
                    label: formatHorizon(horizon_minutes),
                  }))}
                  value={String(row.horizon_minutes)}
                  onChange={setChosen}
                />
              </div>
              <div className="grid gap-px border-t border-line bg-line xl:grid-cols-2">
                <div className="min-w-0 bg-white">
                  <RecallTable levels={levels} row={row} />
                  <Conclusion row={row} />
                </div>
                <div className="min-w-0 bg-white">
                  <ConfusionMatrix levels={levels} row={row} />
                </div>
              </div>
            </>
          );
        }}
      </QueryContent>
    </Panel>
  );
}
