import { QueryContent } from "@/components/analytics/query-content";
import { Panel } from "@/components/panel";
import { formatDecimal } from "@/lib/format";
import { describePlace, describePosition, type ImportantJunctions, type NetworkSummary } from "@/lib/network";
import type { QueryResult } from "@/lib/use-query";

interface JunctionListProps {
  result: QueryResult<ImportantJunctions>;
  centre: NetworkSummary["centre"];
  selected: number | null;
  /** Null shows the whole network again. */
  onSelect: (id: number | null) => void;
}

export function JunctionList({ result, centre, selected, onSelect }: JunctionListProps) {
  return (
    <Panel
      title="Important junctions"
      aside={<p className="text-xs text-ink-muted">Share of fastest routes</p>}
    >
      <QueryContent
        result={result}
        subject="important junctions"
        skeletonClass="m-4 h-80"
        isEmpty={({ junctions }) => junctions.length === 0}
        emptyText="The network has no important junctions."
      >
        {({ junctions }) => (
          <>
            <ol>
              {junctions.map((junction) => (
                <li key={junction.id} className="border-b border-line">
                  <button
                    type="button"
                    aria-pressed={junction.id === selected}
                    onClick={() => onSelect(junction.id === selected ? null : junction.id)}
                    className="flex w-full cursor-pointer items-center gap-3 px-4 py-1.5 text-left -outline-offset-2 hover:bg-page aria-pressed:bg-page aria-pressed:font-semibold"
                  >
                    <span
                      className={`flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold text-white ${junction.id === selected ? "bg-ink outline-2 outline-offset-1 outline-brand" : "bg-ink"}`}
                    >
                      {junction.rank}
                    </span>
                    <span className="min-w-0 flex-1">
                      {describePlace(junction)}
                      <span className="block text-xs font-normal text-ink-muted">
                        {describePosition(junction, centre)}
                      </span>
                    </span>
                    <span>{formatDecimal(junction.route_share * 100)}%</span>
                  </button>
                </li>
              ))}
            </ol>
            <p className="px-4 py-2 text-xs text-ink-muted">
              Share of the fastest routes between all places that pass through the
              junction, at free-flow speed. This describes the structure of the network,
              not traffic volume.
            </p>
          </>
        )}
      </QueryContent>
    </Panel>
  );
}
