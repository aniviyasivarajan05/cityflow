"use client";

import { useCallback, useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Choice } from "@/components/choice";
import { AlertFilterBar, findDateProblem } from "@/components/incidents/alert-filters";
import { AlertList } from "@/components/incidents/alert-list";
import { AlertLegend, AlertMap } from "@/components/incidents/alert-map";
import { AlertPanel } from "@/components/incidents/alert-panel";
import { QualityPanel } from "@/components/incidents/quality-panel";
import { SourceFooter } from "@/components/incidents/source-footer";
import { SourceLabel } from "@/components/incidents/source-label";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import {
  getAlert,
  getAlertPoints,
  getAlerts,
  getAlertsInfo,
  NO_FILTERS,
  PAGE_SIZE,
  SOURCES,
  toAlertQuery,
  type AlertFilters,
  type AlertPoint,
  type Source,
  type SourceInfo,
} from "@/lib/alerts";
import { ApiError } from "@/lib/api";
import { useQuery } from "@/lib/use-query";

const NONE = "No alert matches the filters.";
const NO_POINTS: AlertPoint[] = [];

function Alerts({ info, onChanged }: { info: SourceInfo; onChanged: () => void }) {
  const { source } = info;
  const simulated = source === "simulated";
  const [filters, setFilters] = useState<AlertFilters>(NO_FILTERS);
  // The last valid filters stay in use while a date is being typed.
  const [applied, setApplied] = useState<AlertFilters>(NO_FILTERS);
  const [offset, setOffset] = useState(0);
  const [chosen, setChosen] = useState<string | null>(null);

  const query = toAlertQuery(source, applied);
  const page = new URLSearchParams({
    sort: applied.sort,
    limit: String(PAGE_SIZE),
    offset: String(offset),
  });
  const list = useQuery(`${query}&${page}`, getAlerts);
  const points = useQuery(query, getAlertPoints);
  const first = list.status === "success" ? list.data.alerts[0]?.id : undefined;
  const selected = chosen ?? first ?? null;
  const alert = useQuery(selected, getAlert);
  const details = alert.status === "success" && alert.data.id === selected ? alert.data : null;

  function changeFilters(next: AlertFilters) {
    setFilters(next);
    if (findDateProblem(next, info)) return;
    setApplied(next);
    setOffset(0);
    setChosen(null);
  }

  return (
    <>
      <Panel title="Filters">
        <AlertFilterBar info={info} filters={filters} onChange={changeFilters} />
      </Panel>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-4">
          <Panel title="Map of alerts" aside={<SourceLabel source={source} />}>
            <div className="flex h-[22rem] flex-col lg:h-[26rem]">
              <QueryContent result={points} subject="map of alerts" skeletonClass="flex-1">
                {(data) => (
                  <AlertMap
                    source={source}
                    points={data.points.length ? data.points : NO_POINTS}
                    details={details}
                    selected={selected}
                    onSelect={setChosen}
                  />
                )}
              </QueryContent>
            </div>
            <div className="space-y-1 border-t border-line px-4 py-2">
              <AlertLegend simulated={simulated} />
              <p className="text-xs text-ink-muted">
                Several alerts can start at the same place. Click again to see the next one, or
                use the list.
              </p>
            </div>
          </Panel>
          <Panel title="Alerts" aside={<SourceLabel source={source} />}>
            <QueryContent
              result={list}
              subject="alerts"
              skeletonClass="m-4 h-96"
              isEmpty={({ alerts }) => alerts.length === 0}
              emptyText={NONE}
            >
              {(data) => (
                <AlertList
                  list={data}
                  selected={selected}
                  onSelect={setChosen}
                  onPage={(next) => {
                    setOffset(next);
                    setChosen(null);
                  }}
                />
              )}
            </QueryContent>
          </Panel>
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <AlertPanel
            source={source}
            result={alert}
            selected={selected}
            onChanged={(changed) => {
              // Keeps the alert in view, also if it no longer matches the filters.
              setChosen(changed.id);
              alert.retry();
              list.retry();
              points.retry();
              onChanged();
            }}
          />
        </div>
      </div>
      <QualityPanel info={info} />
      <SourceFooter info={info} />
    </>
  );
}

export function IncidentCenter() {
  const [source, setSource] = useState<Source>("historical_replay");
  const info = useQuery("info", getAlertsInfo);
  const { retry } = info;
  const reload = useCallback(() => retry(), [retry]);
  const found =
    info.status === "success"
      ? info.data.sources.find((entry) => entry.source === source)
      : undefined;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-[22px] leading-8 font-semibold">Incident Center</h1>
            <SourceLabel source={source} />
          </div>
          <p className="mt-1 max-w-3xl text-ink-muted">
            {source === "simulated"
              ? "Unusual traffic on simulated days in central Thrissur. Nothing was measured."
              : "Unusual traffic and sensor faults at freeway sensors in the San Francisco Bay Area, found in readings from May and June 2017."}{" "}
            The cause of an alert is unknown.
          </p>
        </div>
        <div className="w-full max-w-md bg-white">
          <Choice label="Source" options={SOURCES} value={source} onChange={setSource} />
        </div>
      </div>
      {info.status === "loading" && (
        <Loading label="Loading alerts…">
          <Skeleton className="h-24" />
          <Skeleton className="mt-4 h-[27rem]" />
        </Loading>
      )}
      {info.status === "error" && (
        <div className="rounded-md border border-line bg-white">
          <Unavailable
            title="Alerts unavailable"
            description={
              info.error instanceof ApiError
                ? `${info.error.message.replace(/\.$/, "")}.`
                : "The alerts could not be loaded."
            }
            retryLabel="Reload alerts"
            onRetry={retry}
          />
        </div>
      )}
      {info.status === "success" &&
        (found && found.total > 0 ? (
          // Filters and the selection belong to one source.
          <Alerts key={source} info={found} onChanged={reload} />
        ) : (
          <p className="rounded-md border border-line bg-white p-4 text-ink-muted">
            No alerts are stored for this source.
          </p>
        ))}
    </div>
  );
}
