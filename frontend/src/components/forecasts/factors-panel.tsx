"use client";

import { useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Panel } from "@/components/panel";
import type { ModelInformation } from "@/lib/forecasts";
import { formatDecimal } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";

const ROWS = 6;
const CONDITIONS = [
  { key: "all", label: "All conditions" },
  { key: "congested", label: "Congested periods" },
] as const;

export function FactorsPanel({ result }: { result: QueryResult<ModelInformation> }) {
  const [condition, setCondition] = useState<"all" | "congested">("all");

  return (
    <Panel
      title="Main factors in the forecasts"
      aside={
        <div role="group" aria-label="Conditions" className="flex gap-3 text-xs">
          {CONDITIONS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-pressed={condition === key}
              onClick={() => setCondition(key)}
              className="h-6 cursor-pointer font-medium text-ink-muted underline-offset-4 hover:text-ink aria-pressed:text-ink aria-pressed:underline"
            >
              {label}
            </button>
          ))}
        </div>
      }
    >
      <QueryContent result={result} subject="main factors" skeletonClass="m-4 h-68">
        {({ factors, factor_method }) => {
          const rows = factors[condition].slice(0, ROWS);
          const highest = Math.max(...rows.map(({ importance_kmh }) => importance_kmh));
          return (
            <div className="px-4 py-3">
              <ol
                aria-label="Average effect on the forecast in km/h"
                className="space-y-2.5"
              >
                {rows.map(({ feature, label, importance_kmh }) => (
                  <li key={feature}>
                    <div className="flex items-baseline justify-between gap-4">
                      <span>{label}</span>
                      <span className="font-semibold whitespace-nowrap">
                        {formatDecimal(importance_kmh)} km/h
                      </span>
                    </div>
                    <span
                      aria-hidden="true"
                      className="mt-1 block h-1.5 rounded-xs bg-data-speed"
                      style={{ width: `${(100 * importance_kmh) / highest}%` }}
                    />
                  </li>
                ))}
              </ol>
              <p className="mt-3 text-xs text-ink-muted">
                {factor_method === "shap"
                  ? "Average amount by which each input moves a forecast up or down (SHAP values), over all horizons."
                  : "Average amount by which a forecast moves when this input is exchanged with that of another sensor or time, over all horizons. Inputs are related, so the amounts do not add up."}{" "}
                A forecast is made at the issue time and applies
                to the target time. “Usual” refers to the same weekday and time
                in the training period. These values describe how the model uses its
                inputs. They do not show what causes congestion.
              </p>
            </div>
          );
        }}
      </QueryContent>
    </Panel>
  );
}
