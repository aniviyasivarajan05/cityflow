import { QueryContent } from "@/components/analytics/query-content";
import { AlertPlot, AlertPlotLegend } from "@/components/incidents/alert-plot";
import { SeverityMark } from "@/components/incidents/severity-mark";
import { SourceLabel } from "@/components/incidents/source-label";
import { StatusForm } from "@/components/incidents/status-form";
import { Panel } from "@/components/panel";
import {
  formatAlertDay,
  formatAlertTimes,
  formatDuration,
  KINDS,
  type AlertDetails,
  type Source,
} from "@/lib/alerts";
import { getLevelLabel } from "@/lib/congestion";
import { formatDecimal } from "@/lib/format";
import type { QueryResult } from "@/lib/use-query";
import type { ReactNode } from "react";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-t border-line px-4 py-1.5">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-right font-semibold">{children}</dd>
    </div>
  );
}

function Details({ details }: { details: AlertDetails }) {
  const { figures, sites, time_zone } = details;
  const speeds = figures.lowest_speed_kmh !== null && figures.normal_speed_kmh !== null;
  return (
    <>
      <div className="px-4 py-3">
        <p className="font-semibold">{KINDS[details.kind]}</p>
        <p className="break-words">{details.place}</p>
        <p className="mt-2">{details.reason}</p>
        {details.level !== null && (
          <p className="mt-1 text-xs text-ink-muted">The cause is unknown.</p>
        )}
        {details.outdated && (
          <p className="mt-1 text-xs">
            The detection no longer finds this alert. It is kept because its status was
            changed.
          </p>
        )}
      </div>
      <dl>
        <Row label="Day">{formatAlertDay(details, time_zone)}</Row>
        <Row label="Time">{formatAlertTimes(details, time_zone)}</Row>
        <Row label="Length">{formatDuration(figures.duration_minutes)}</Row>
        <Row label="Noticed after">{formatDuration(details.detection_minutes)}</Row>
        <Row label="Severity">
          <SeverityMark severity={details.severity} />
        </Row>
        {details.level && <Row label="Worst level">{getLevelLabel(details.level)}</Row>}
        {speeds && (
          <Row label="Lowest speed">
            {formatDecimal(figures.lowest_speed_kmh!)} km/h, normal{" "}
            {formatDecimal(figures.normal_speed_kmh!)}
          </Row>
        )}
      </dl>
      <div className="border-t border-line pt-3">
        <h3 className="px-4 font-semibold">Actual against normal speed</h3>
        <p className="px-4 text-xs break-words text-ink-muted">{sites[0]?.name}</p>
        {details.series.length > 0 ? (
          <>
            <div className="px-4 pt-1">
              <AlertPlotLegend />
            </div>
            <AlertPlot details={details} />
          </>
        ) : (
          <p className="p-4 text-ink-muted">No speeds are stored for this alert.</p>
        )}
      </div>
      {sites.length > 1 && (
        <details className="border-t border-line">
          <summary className="cursor-pointer px-4 py-2 font-medium -outline-offset-2">
            All {sites.length} places
          </summary>
          <ul className="max-h-64 overflow-y-auto border-t border-line text-xs" tabIndex={0} aria-label="Places of the alert">
            {sites.map((site, index) => (
              <li
                key={`${site.id} ${index}`}
                className="flex flex-wrap justify-between gap-x-3 border-b border-line px-4 py-1.5 last:border-b-0"
              >
                <span>{site.name}</span>
                <span className="text-ink-muted">{formatAlertTimes(site, time_zone)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

interface AlertPanelProps {
  source: Source;
  result: QueryResult<AlertDetails>;
  /** Null if no alert matches the filters. */
  selected: string | null;
  onChanged: (details: AlertDetails) => void;
}

export function AlertPanel({ source, result, selected, onChanged }: AlertPanelProps) {
  return (
    <Panel title="Selected alert" aside={<SourceLabel source={source} />}>
      {selected !== null ? (
        <QueryContent result={result} subject="alert" skeletonClass="m-4 h-96">
          {(details) => (
            <>
              <Details details={details} />
              {/* A new form for each alert, so a note is never sent with another one. */}
              <StatusForm
                key={details.id}
                details={details}
                waiting={details.id !== selected}
                onChanged={onChanged}
                onReload={result.retry}
              />
            </>
          )}
        </QueryContent>
      ) : (
        <p className="p-4 text-ink-muted">No alert selected.</p>
      )}
    </Panel>
  );
}
