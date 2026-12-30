import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { formatNumber } from "@/lib/format";

interface MeasurementProps {
  icon: LucideIcon;
  label: string;
  /** Numbers are formatted, text is shown as it is. */
  value: number | string | null;
  unit?: string;
  className?: string;
  children?: ReactNode;
}

/** One entry of a description list, so it must be placed inside a `dl`. */
export function Measurement({
  icon: Icon,
  label,
  value,
  unit,
  className = "",
  children,
}: MeasurementProps) {
  return (
    <div className={`flex flex-col justify-center bg-white px-4 py-3 ${className}`}>
      <dt className="flex items-center gap-2 text-ink-muted">
        <Icon aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.5} />
        {label}
      </dt>
      <dd className="mt-1 flex flex-wrap items-baseline gap-x-3">
        {value === null ? (
          <span className="text-ink-muted">Not available</span>
        ) : (
          <span className="whitespace-nowrap">
            <span className="text-2xl font-semibold">
              {typeof value === "number" ? formatNumber(value) : value}
            </span>
            {unit && <span className="text-ink-muted"> {unit}</span>}
          </span>
        )}
        {children}
      </dd>
    </div>
  );
}

/** A two-column grid whose 1px gaps show the line colour as dividers. */
export function MeasurementGrid({ children }: { children: ReactNode }) {
  return (
    <dl className="grid flex-1 grid-cols-2 gap-px bg-line">{children}</dl>
  );
}
