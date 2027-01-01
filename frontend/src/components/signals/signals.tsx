"use client";

import { useState } from "react";
import { QueryContent } from "@/components/analytics/query-content";
import { Choice } from "@/components/choice";
import { Panel } from "@/components/panel";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import {
  JunctionsPanel,
  MethodPanel,
  RulesPanel,
  SignalFooter,
  UseNotice,
} from "@/components/signals/method-panels";
import { PhaseDiagram } from "@/components/signals/phase-diagram";
import { ApproachesPanel, AreaPanel, PlansPanel } from "@/components/signals/result-tables";
import { SignalLegend, SignalMap } from "@/components/signals/signal-map";
import { ReplacedResults } from "@/components/traffic/replaced-results";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import { ApiError } from "@/lib/api";
import {
  getComparison,
  getOverview,
  getRule,
  getScope,
  PLAN_LABELS,
  SCOPE_LABELS,
  type PlanKind,
  type Scope,
  type SignalComparison,
  type SignalOverview,
} from "@/lib/signals";
import { useQuery } from "@/lib/use-query";

interface ResultsProps {
  overview: SignalOverview;
  comparison: SignalComparison;
  selected: string;
}

function Results({ overview, comparison, selected }: ResultsProps) {
  const [plan, setPlan] = useState<PlanKind>("fixed");
  const { plans, timings, scope } = comparison;
  const shown = plans.find((row) => row.plan === plan) ?? plans[0];
  // While the other group loads, the previous results stay and need a junction of their own.
  const junction =
    overview.junctions.find((row) => row.key === selected && getScope(row.kind) === scope) ??
    overview.junctions.find((row) => getScope(row.kind) === scope)!;
  return (
    <div className="space-y-4">
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <PlansPanel plans={plans} scope={scope} needDetectors={overview.need_detectors} />
        <PhaseDiagram
          junction={junction}
          timings={timings.filter((timing) => timing.junction === junction.key)}
          needDetectors={overview.need_detectors}
          amber={getRule(overview.rules, "amber_s")}
          allRed={getRule(overview.rules, "all_red_s")}
        />
      </div>
      <div className="rounded-md border border-line bg-white px-4 py-3">
        <p className="mb-1.5 text-xs font-medium text-ink-muted">Plan in the two tables below</p>
        <div className="max-w-xl max-sm:text-xs">
          <Choice
            label="Plan"
            options={plans.map((row) => ({ key: row.plan, label: PLAN_LABELS[row.plan] }))}
            value={shown.plan}
            onChange={setPlan}
          />
        </div>
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <ApproachesPanel
          plan={shown}
          scope={scope}
          junction={junction}
          reach={getRule(overview.design, "reach_m")}
        />
        <AreaPanel plan={shown} scope={scope} />
      </div>
    </div>
  );
}

function Explorer({ overview, onReload }: { overview: SignalOverview; onReload: () => void }) {
  const { cases, junctions } = overview;
  const [name, setName] = useState(cases[0].key);
  const [selected, setSelected] = useState(junctions[0].key);
  const scope = getScope(junctions.find(({ key }) => key === selected)!.kind);
  const result = useQuery(`${name}:${scope}`, getComparison);
  const chosen = cases.find(({ key }) => key === name)!;

  function changeScope(next: Scope) {
    const first = junctions.find(({ kind }) => getScope(kind) === next);
    if (first) setSelected(first.key);
  }
  // The results were replaced since the page was opened.
  if (result.status === "success" && result.data.version !== overview.version) {
    return <ReplacedResults onReload={onReload} />;
  }
  return (
    <>
      {overview.outdated && (
        <p role="status" className="rounded-md border border-line bg-white px-4 py-3">
          <strong>Outdated results.</strong> The road network or the simulated weekday has changed
          since this comparison. It describes the earlier roads.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_26rem]">
        <Panel title="Signals in central Thrissur" aside={<SimulatedLabel />}>
          <div className="flex h-[24rem] flex-col lg:h-auto lg:min-h-[30rem] lg:flex-1">
            <SignalMap
              signals={overview.inventory.signals}
              junctions={junctions}
              selected={selected}
              onSelect={setSelected}
            />
          </div>
          <div className="border-t border-line px-4 py-2">
            <SignalLegend />
          </div>
        </Panel>
        <JunctionsPanel overview={overview} selected={selected} onSelect={setSelected} />
      </div>

      <div className="grid gap-x-6 gap-y-3 rounded-md border border-line bg-white px-4 py-3 max-sm:text-xs md:grid-cols-2">
        <div>
          <p className="mb-1.5 text-xs font-medium text-ink-muted">Traffic</p>
          <Choice
            label="Traffic"
            options={cases.map(({ key, label }) => ({ key, label }))}
            value={name}
            onChange={setName}
          />
          <p aria-live="polite" className="mt-1.5 text-xs text-ink-muted">
            {chosen.description}
          </p>
        </div>
        <div>
          <p className="mb-1.5 text-xs font-medium text-ink-muted">Junctions</p>
          <Choice
            label="Junctions"
            options={(["mapped", "hypothetical"] as const).map((key) => ({
              key,
              label: SCOPE_LABELS[key],
              disabled: !junctions.some(({ kind }) => getScope(kind) === key),
            }))}
            value={scope}
            onChange={changeScope}
          />
          <p aria-live="polite" className="mt-1.5 text-xs text-ink-muted">
            {scope === "mapped"
              ? "New plans at signals whose positions are mapped"
              : "Signals that do not exist, compared with the junctions without signals"}
          </p>
        </div>
      </div>

      <QueryContent
        result={result}
        subject="comparison of plans"
        skeletonClass="h-96"
        isEmpty={({ plans }) => plans.length === 0}
        emptyText="There are no results for these junctions."
      >
        {(comparison) => (
          <Results overview={overview} comparison={comparison} selected={selected} />
        )}
      </QueryContent>

      <div className="grid items-start gap-4 xl:grid-cols-2">
        <MethodPanel overview={overview} />
        <RulesPanel overview={overview} />
      </div>
      <SignalFooter overview={overview} />
    </>
  );
}

function Content() {
  const overview = useQuery("overview", getOverview);
  if (overview.status === "error") {
    return (
      <div className="rounded-md border border-line bg-white">
        <Unavailable
          title="Signal comparison unavailable"
          description={
            overview.error instanceof ApiError
              ? `${overview.error.message}.`
              : "The signal comparison could not be loaded."
          }
          retryLabel="Reload signal comparison"
          onRetry={overview.retry}
        />
      </div>
    );
  }
  if (overview.status !== "success") {
    return (
      <Loading label="Loading signal comparison…">
        <Skeleton className="h-[30rem]" />
        <Skeleton className="mt-4 h-96" />
      </Loading>
    );
  }
  if (overview.data.junctions.length === 0 || overview.data.cases.length === 0) {
    return (
      <p className="rounded-md border border-line bg-white p-4 text-ink-muted">
        The comparison holds no junctions.
      </p>
    );
  }
  return (
    <Explorer
      key={overview.data.version}
      overview={overview.data}
      onReload={overview.retry}
    />
  );
}

export function Signals() {
  return (
    <div className="space-y-4">
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-[22px] leading-8 font-semibold">Signals</h1>
          <SimulatedLabel />
        </div>
        <p className="mt-1 max-w-4xl text-ink-muted">
          Stored comparison of traffic signal plans in a computer simulation of central Thrissur.
          Vehicles and routes come from documented assumptions, because there are no traffic
          counts.
        </p>
      </div>
      <UseNotice />
      <Content />
    </div>
  );
}
