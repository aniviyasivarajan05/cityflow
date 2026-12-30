import {
  CircleCheck,
  CircleHelp,
  CircleX,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";

export type StatusTone = "success" | "warning" | "danger" | "unknown";

export interface Status {
  tone: StatusTone;
  label: string;
}

const tones: Record<StatusTone, { icon: LucideIcon; color: string }> = {
  success: { icon: CircleCheck, color: "text-success" },
  warning: { icon: TriangleAlert, color: "text-warning" },
  danger: { icon: CircleX, color: "text-danger" },
  unknown: { icon: CircleHelp, color: "text-ink-muted" },
};

export function StatusLabel({ tone, label }: Status) {
  const { icon: Icon, color } = tones[tone];

  return (
    <span className="inline-flex items-center gap-1.5 font-medium">
      <Icon
        aria-hidden="true"
        className={`size-4 shrink-0 ${color}`}
        strokeWidth={1.5}
      />
      {label}
    </span>
  );
}
