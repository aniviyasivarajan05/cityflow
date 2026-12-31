import { History } from "lucide-react";
import { SimulatedLabel } from "@/components/traffic/simulated-label";
import type { Source } from "@/lib/alerts";

/** Marks where alerts come from. Neither source shows the present traffic. */
export function SourceLabel({ source }: { source: Source }) {
  if (source === "simulated") return <SimulatedLabel />;
  return (
    <p className="flex items-center gap-1.5 rounded-md border border-line bg-white px-2 py-1 text-xs font-medium">
      <History aria-hidden="true" className="size-4" strokeWidth={1.5} />
      Historical replay, 2017
    </p>
  );
}
