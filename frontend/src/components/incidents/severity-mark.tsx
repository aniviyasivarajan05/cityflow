import { SEVERITIES, type Severity } from "@/lib/alerts";

const BARS: Record<Severity, number> = { low: 1, medium: 2, high: 3 };

/** The severity in words, with one to three bars. */
export function SeverityMark({ severity }: { severity: Severity }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <svg aria-hidden="true" width="14" height="12">
        {[1, 2, 3].map((bar) => (
          <rect
            key={bar}
            x={(bar - 1) * 5}
            y={12 - bar * 4}
            width="3.5"
            height={bar * 4}
            className={bar <= BARS[severity] ? "fill-ink" : "fill-line"}
          />
        ))}
      </svg>
      {SEVERITIES[severity]}
    </span>
  );
}
