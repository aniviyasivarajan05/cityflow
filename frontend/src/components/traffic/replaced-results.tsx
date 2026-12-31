import { Unavailable } from "@/components/request-state";

/** Shown instead of results from two different simulations. */
export function ReplacedResults({ onReload }: { onReload: () => void }) {
  return (
    <div role="status" className="rounded-md border border-line bg-white">
      <Unavailable
        title="New results are available"
        description="The simulation was repeated with other roads or assumptions while this page was open."
        retryLabel="Show the new results"
        onRetry={onReload}
      />
    </div>
  );
}
