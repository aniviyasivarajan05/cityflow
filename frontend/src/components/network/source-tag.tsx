import type { Sourced } from "@/lib/network";

const LABELS = { mapped: "Mapped", assumed: "Assumed", corrected: "Corrected" };

/** Differs by border and wording, so it does not depend on colour. */
export function SourceTag({ source }: Pick<Sourced<unknown>, "source">) {
  return (
    <span
      className={`rounded-sm border px-1.5 text-xs whitespace-nowrap ${
        source === "mapped"
          ? "border-ink bg-white text-ink"
          : "border-dashed border-ink-muted bg-page text-ink-muted"
      }`}
    >
      {LABELS[source]}
    </span>
  );
}
