import { FlaskConical } from "lucide-react";

/** Marks everything that comes from the simulation. */
export function SimulatedLabel() {
  return (
    <p className="flex items-center gap-1.5 rounded-md border border-line bg-white px-2 py-1 text-xs font-medium">
      <FlaskConical aria-hidden="true" className="size-4" strokeWidth={1.5} />
      Simulated traffic
    </p>
  );
}
