import { CarFront, Clock, Database, Gauge } from "lucide-react";
import { QueryContent } from "@/components/analytics/query-content";
import { Measurement } from "@/components/measurement";
import type { Summary } from "@/lib/analytics";
import { formatHour, formatNumber, formatPercent } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";

const note = "text-xs text-ink-muted";
const cell = "min-w-0";

export function KeyFigures({ result }: { result: QueryResult<Summary> }) {
  return (
    <section
      aria-label="Key figures"
      className="flex min-h-24 flex-col overflow-hidden rounded-md border border-line bg-white"
    >
      <QueryContent
        result={result}
        subject="key figures"
        skeletonClass="m-4 min-h-14 flex-1"
        isEmpty={({ analysed_readings }) => analysed_readings === 0}
      >
        {(summary) => (
          <dl className="grid flex-1 grid-cols-2 gap-px bg-line lg:grid-cols-4">
            <Measurement
              icon={Gauge}
              label="Average speed"
              value={summary.average_speed_kmh}
              unit="km/h"
              className={cell}
            />
            <Measurement
              icon={CarFront}
              label="Congestion rate"
              value={
                summary.congestion_rate === null
                  ? null
                  : formatPercent(summary.congestion_rate)
              }
              className={cell}
            >
              <span className={note}>of readings</span>
            </Measurement>
            <Measurement
              icon={Clock}
              label="Worst hour"
              value={
                summary.worst_hour ? formatHour(summary.worst_hour.hour) : "None"
              }
              className={cell}
            >
              <span className={note}>
                {summary.worst_hour
                  ? `${formatPercent(summary.worst_hour.congestion_rate)} congested`
                  : "No congestion"}
              </span>
            </Measurement>
            <Measurement
              icon={Database}
              label="Data coverage"
              value={formatPercent(summary.coverage)}
              className={cell}
            >
              <span className={note}>
                {formatNumber(summary.sensors)} sensors, {summary.days}{" "}
                {summary.days === 1 ? "day" : "days"}
              </span>
            </Measurement>
          </dl>
        )}
      </QueryContent>
    </section>
  );
}
