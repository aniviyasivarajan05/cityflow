import type { ScaleStep } from "@/lib/analytics";

interface ScaleLegendProps {
  title: string;
  steps: ScaleStep[];
  /** Explains marks without a value. */
  emptyLabel?: string;
}

export function ScaleLegend({ title, steps, emptyLabel }: ScaleLegendProps) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      <p className="font-medium">{title}</p>
      <ul aria-label={title} className="flex flex-wrap gap-x-3 gap-y-1">
        {steps.map(({ label, color }) => (
          <li key={label} className="flex items-center gap-1.5">
            <span className="size-3 rounded-xs" style={{ background: color }} />
            {label}
          </li>
        ))}
        {emptyLabel && (
          <li className="flex items-center gap-1.5">
            <span className="size-3 rounded-full border-2 border-ink-muted bg-white" />
            {emptyLabel}
          </li>
        )}
      </ul>
    </div>
  );
}
