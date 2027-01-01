"use client";

import { Check, CircleHelp, TrendingDown, TrendingUp } from "lucide-react";
import { useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Choice } from "@/components/choice";
import { Panel } from "@/components/panel";
import {
  formatHorizon,
  type ComparedHorizon,
  type ComparedModel,
  type ErrorDifference,
  type ModelComparison,
} from "@/lib/forecasts";
import { formatDecimal } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";

const cell = "px-1.5 py-1.5 text-right align-top sm:px-3 last:pr-4";
const rowHeader = "py-1.5 pr-1 pl-4 text-left align-top font-medium";

const formatTwo = (value: number) =>
  value.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const showSigned = (value: number) => formatDecimal(value).replace("-", "−");
const showShare = (share: number | null) =>
  share === null ? null : `${formatDecimal(100 * share)}%`;

const CONDITIONS = [
  { key: "all", label: "All" },
  { key: "congested", label: "Congested" },
] as const;
type Condition = (typeof CONDITIONS)[number]["key"];

const MEASURES = [
  { key: "mae", label: "Error" },
  { key: "rmse", label: "RMSE" },
  { key: "coverage", label: "Interval" },
  { key: "recall", label: "Levels" },
] as const;
type Measure = (typeof MEASURES)[number]["key"];

const EXPLANATIONS: Record<Measure, string> = {
  mae: "Mean absolute error in km/h. Smaller is better.",
  rmse: "Root mean squared error in km/h, which weighs large errors more. Smaller is better.",
  coverage:
    "Share of the observed speeds inside the 80% interval. Closer to 80% is better. Only models with an interval are listed.",
  recall:
    "Share of the observed readings whose congestion level was forecast, averaged over the four levels. Higher is better. It covers all conditions.",
};

const FAMILIES: [ComparedModel["family"], string][] = [
  ["baseline", "Simple methods"],
  ["machine_learning", "Machine learning"],
  ["neural_network", "Neural networks"],
];

interface Figure {
  text: string;
  spread: number | null;
}

function getFigure(
  horizon: ComparedHorizon,
  measure: Measure,
  condition: Condition,
): Figure | null {
  const row = horizon[condition];
  if (measure === "mae") return { text: formatTwo(row.mae_kmh), spread: row.mae_spread_kmh };
  if (measure === "rmse") {
    return { text: formatTwo(row.rmse_kmh), spread: row.rmse_spread_kmh };
  }
  const share = measure === "coverage" ? row.coverage : horizon.average_recall;
  const text = showShare(share);
  return text === null ? null : { text, spread: null };
}

function ModelRows({
  models,
  measure,
  condition,
}: {
  models: ComparedModel[];
  measure: Measure;
  condition: Condition;
}) {
  return models.map((model) => (
    <tr
      key={model.name}
      className={`border-b border-line ${model.in_use ? "bg-page font-semibold" : ""}`}
    >
      <th scope="row" className={rowHeader}>
        {model.label}
        {model.in_use && (
          <span className="flex items-center gap-1 text-xs font-medium">
            <Check aria-hidden="true" className="size-3.5" strokeWidth={2} />
            In use
          </span>
        )}
      </th>
      {model.horizons.map((horizon) => {
        const figure = getFigure(horizon, measure, condition);
        return (
          <td key={horizon.horizon_minutes} className={cell}>
            {figure?.text}
            {figure && figure.spread !== null && (
              <span className="block text-xs font-normal whitespace-nowrap text-ink-muted">
                ± {figure.spread.toFixed(3)}
              </span>
            )}
          </td>
        );
      })}
    </tr>
  ));
}

const VERDICTS = {
  better: { text: "Clearly lower error", Icon: TrendingDown, color: "text-success" },
  worse: { text: "Clearly higher error", Icon: TrendingUp, color: "text-danger" },
  not_clear: { text: "Not clear", Icon: CircleHelp, color: "text-ink-muted" },
};

function Difference({ value }: { value: ErrorDifference }) {
  const { text, Icon, color } = VERDICTS[value.verdict];
  const size = Math.abs(value.improvement_percent);
  // Limits with the same sign are sizes of one change. Otherwise the sign tells them apart.
  const [low, high] =
    value.verdict === "not_clear"
      ? value.interval.map((limit) => -limit).toReversed()
      : value.interval.map(Math.abs).toSorted((a, b) => a - b);
  return (
    <>
      <span className="font-semibold whitespace-nowrap">
        {formatDecimal(size)}% {value.improvement_percent < 0 ? "higher" : "lower"}
      </span>
      <span className="block text-xs text-ink-muted">
        {showSigned(low)} to {showSigned(high)}%
      </span>
      <span className="mt-0.5 flex items-start justify-end gap-1 text-xs">
        <Icon aria-hidden="true" className={`size-4 shrink-0 ${color}`} strokeWidth={1.5} />
        {text}
      </span>
    </>
  );
}

function NetworkTable({ comparison }: { comparison: ModelComparison }) {
  const { differences, models, reference } = comparison;
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="px-4 pt-3 pb-1 text-left font-semibold">
          Error of the neural networks compared with {reference}
        </caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pl-4 text-left font-medium">
              Average of the horizons
            </th>
            <th scope="col" className={`${cell} font-medium`}>
              Validation period
            </th>
            <th scope="col" className={`${cell} font-medium`}>
              Test period
            </th>
          </tr>
        </thead>
        <tbody>
          {differences.map(({ name, validation, test }) => (
            <tr key={name} className="border-b border-line">
              <th scope="row" className={rowHeader}>
                {models.find((model) => model.name === name)?.label ?? name}
              </th>
              <td className={cell}>
                <Difference value={validation} />
              </td>
              <td className={cell}>
                <Difference value={test} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="px-4 py-2 text-xs text-ink-muted">
        With 95% confidence intervals from resampling whole days. The choice of the model
        uses the validation period only.
      </p>
    </div>
  );
}

function SizeTable({ models }: { models: ComparedModel[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="px-4 pt-3 pb-1 text-left font-semibold">Size and speed</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            {["Model", "Size (MB)", "Training (min)", "Forecast (ms)"].map((title, index) => (
              <th
                key={title}
                scope="col"
                className={index === 0 ? "py-2 pl-4 text-left font-medium" : `${cell} font-medium`}
              >
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {models.map(({ name, label, size }) =>
            size === null ? null : (
              <tr key={name} className="border-b border-line">
                <th scope="row" className={rowHeader}>
                  {label}
                </th>
                <td className={cell}>{formatTwo(size.megabytes)}</td>
                <td className={cell}>{formatDecimal(size.training_minutes)}</td>
                <td className={cell}>{formatDecimal(size.forecast_milliseconds)}</td>
              </tr>
            ),
          )}
        </tbody>
      </table>
      <p className="px-4 py-2 text-xs text-ink-muted">
        On a laptop processor, including the models for the interval. Training is one run
        without tuning. A forecast covers all sensors and horizons.
      </p>
    </div>
  );
}

function explainChoice({ models, in_use, reference, chosen }: ModelComparison): string {
  if (chosen === reference) {
    return `No neural network was clearly better than ${reference} on the validation period, so the model was not changed.`;
  }
  const reason = `On the validation period, the average error of the ${chosen} model was clearly lower than that of ${reference}`;
  if (in_use !== chosen) return `${reason}, but its forecasts have not been loaded.`;
  const getRmse = (label: string) => {
    const horizons = models.find((model) => model.label === label)?.horizons ?? [];
    return horizons.reduce((sum, { all }) => sum + all.rmse_kmh, 0) / horizons.length;
  };
  const [rmse, before] = [getRmse(chosen), getRmse(reference)];
  const drawback =
    rmse > before
      ? ` Its RMSE on the test period, which weighs large errors more, is higher than before: ${formatTwo(rmse)} instead of ${formatTwo(before)} km/h on average over the horizons.`
      : "";
  return `${reason}, so it replaced ${reference}.${drawback}`;
}

function Comparison({ comparison }: { comparison: ModelComparison }) {
  const [measure, setMeasure] = useState<Measure>("mae");
  const [condition, setCondition] = useState<Condition>("all");
  const { models, in_use, test_windows } = comparison;
  const hasFigures = (model: ComparedModel) =>
    model.horizons.some((horizon) => getFigure(horizon, measure, condition) !== null);
  const runs = Math.max(...models.map(({ training_runs }) => training_runs));

  return (
    <>
      <p className="border-b border-line px-4 py-3">
        <strong className="font-semibold">
          All forecasts shown on this page come from the {in_use} model.
        </strong>{" "}
        {explainChoice(comparison)} The neural networks use the history of the sensor itself
        and the time, but no neighbouring sensors, which {comparison.reference} does use.
      </p>
      <div className="grid gap-3 px-4 py-3 md:grid-cols-[minmax(0,26rem)_minmax(0,14rem)]">
        <Choice label="Measure" options={MEASURES} value={measure} onChange={setMeasure} />
        <Choice
          label="Conditions of the comparison"
          options={CONDITIONS.map((option) => ({
            ...option,
            disabled: measure === "recall",
          }))}
          value={measure === "recall" ? "all" : condition}
          onChange={setCondition}
        />
        <p className="text-xs text-ink-muted md:col-span-2">{EXPLANATIONS[measure]}</p>
      </div>
      <div className="overflow-x-auto border-t border-line">
        <table className="w-full max-sm:text-xs">
          <caption className="sr-only">All models on the test period</caption>
          <thead>
            <tr className="border-b border-line text-xs text-ink-muted">
              <th scope="col" className="py-2 pl-4 text-left font-medium">
                Model
              </th>
              {models[0].horizons.map(({ horizon_minutes }) => (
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
          {FAMILIES.map(([family, title]) => {
            const shown = models.filter(
              (model) => model.family === family && hasFigures(model),
            );
            return shown.length === 0 ? null : (
              <tbody key={family}>
                <tr className="border-b border-line">
                  <th
                    scope="rowgroup"
                    colSpan={models[0].horizons.length + 1}
                    className="px-4 pt-3 pb-1 text-left text-xs font-medium text-ink-muted"
                  >
                    {title}
                  </th>
                </tr>
                <ModelRows models={shown} measure={measure} condition={condition} />
              </tbody>
            );
          })}
        </table>
        <p className="px-4 py-2 text-xs text-ink-muted">
          Every model is scored on the same {test_windows.toLocaleString("en")} windows of the
          test period. Neural networks show the average of {runs} training runs, with ± one
          standard deviation between them.
        </p>
      </div>
      <div className="grid gap-px border-t border-line bg-line xl:grid-cols-2">
        <div className="min-w-0 bg-white">
          <NetworkTable comparison={comparison} />
        </div>
        <div className="min-w-0 bg-white">
          <SizeTable models={models} />
        </div>
      </div>
    </>
  );
}

export function ModelsPanel({ result }: { result: QueryResult<ModelComparison> }) {
  return (
    <Panel
      title="Comparison of all models"
      aside={<p className="text-xs text-ink-muted">Whole test period, same targets</p>}
    >
      <QueryContent
        result={result}
        subject="comparison of all models"
        skeletonClass="m-4 h-96"
        isEmpty={({ models }) => models.length === 0}
        emptyText="No comparison of all models is stored."
      >
        {(comparison) => <Comparison comparison={comparison} />}
      </QueryContent>
    </Panel>
  );
}
