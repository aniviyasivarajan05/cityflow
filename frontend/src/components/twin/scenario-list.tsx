import { useTimeZone } from "@/components/city-provider";
import { STATE_LABELS, type DemandLevel, type Scenario } from "@/lib/digital-twin";
import { formatDateTime, formatPercent } from "@/lib/format";

const cell = "px-2 py-2 text-left align-top last:pr-4";

function describeState({ state, progress, cancel_requested, outdated }: Scenario): string {
  if (state === "running") {
    return cancel_requested ? "Stopping" : `Running, ${formatPercent(Math.round(progress * 100) / 100)}`;
  }
  return state === "finished" && outdated ? "Finished, older settings" : STATE_LABELS[state];
}

interface ScenarioListProps {
  scenarios: Scenario[];
  levels: DemandLevel[];
  selected: string | null;
  onSelect: (id: string) => void;
}

export function ScenarioTable({ scenarios, levels, selected, onSelect }: ScenarioListProps) {
  const timeZone = useTimeZone();
  if (scenarios.length === 0) {
    return (
      <p className="p-4 text-ink-muted">
        There are no scenarios yet. Close a road and start a simulation.
      </p>
    );
  }
  return (
    <div className="max-h-[32rem] overflow-auto">
      <table className="w-full max-sm:text-xs">
        <caption className="sr-only">Scenarios, latest first</caption>
        <thead>
          <tr className="border-b border-line text-xs text-ink-muted">
            <th scope="col" className="py-2 pr-2 pl-4 text-left font-medium">
              Scenario
            </th>
            {["Closed", "Demand level", "State"].map((label) => (
              <th key={label} scope="col" className={`${cell} font-medium`}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {scenarios.map((scenario) => (
            <tr
              key={scenario.id}
              className={`border-b border-line last:border-b-0 ${scenario.id === selected ? "bg-page" : ""}`}
            >
              <th scope="row" className="py-2 pr-2 pl-4 text-left font-medium">
                <button
                  type="button"
                  aria-pressed={scenario.id === selected}
                  onClick={() => onSelect(scenario.id)}
                  className="cursor-pointer text-left underline underline-offset-2 aria-pressed:font-semibold"
                >
                  {scenario.name}
                </button>
                <span className="block text-xs font-normal text-ink-muted">
                  {scenario.example
                    ? "Example, not an official plan"
                    : formatDateTime(scenario.created_at, timeZone)}
                </span>
              </th>
              <td className={cell}>
                {scenario.closure_start} to {scenario.closure_end}
              </td>
              <td className={cell}>
                {levels.find(({ key }) => key === scenario.level)?.label ?? scenario.level}
              </td>
              <td className={cell}>{describeState(scenario)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
