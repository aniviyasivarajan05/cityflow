import type { ReactNode } from "react";

interface ChartTooltipProps {
  title: string;
  rows: { label: string; value: string; color?: string }[];
}

export function ChartTooltip({ title, rows }: ChartTooltipProps): ReactNode {
  return (
    <div className="rounded-md border border-line bg-white px-3 py-2 text-xs whitespace-nowrap shadow-sm">
      <p className="text-ink-muted">{title}</p>
      {rows.map(({ label, value, color }) => (
        <p key={label} className="mt-1 flex items-center gap-2">
          {color && <span className="h-0.5 w-3" style={{ background: color }} />}
          <span className="font-semibold">{value}</span>
          <span className="text-ink-muted">{label}</span>
        </p>
      ))}
    </div>
  );
}
