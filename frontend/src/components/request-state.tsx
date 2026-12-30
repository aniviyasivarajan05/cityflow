import { RotateCw } from "lucide-react";
import type { ReactNode } from "react";

interface RetryButtonProps {
  label: string;
  onClick: () => void;
}

export function RetryButton({ label, onClick }: RetryButtonProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-md border border-line bg-white px-3 font-medium hover:bg-page"
    >
      <RotateCw
        aria-hidden="true"
        className="size-4 text-brand"
        strokeWidth={1.5}
      />
      {label}
    </button>
  );
}

interface LoadingProps {
  label: string;
  children: ReactNode;
}

/** Announces `label` to screen readers while sighted users see the skeleton. */
export function Loading({ label, children }: LoadingProps) {
  return (
    <div role="status" className="flex flex-1 flex-col">
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}

export function Skeleton({ className }: { className: string }) {
  return (
    <div
      aria-hidden="true"
      className={`rounded-sm bg-line motion-safe:animate-pulse ${className}`}
    />
  );
}

interface UnavailableProps {
  title: string;
  description: string;
  retryLabel: string;
  onRetry: () => void;
}

export function Unavailable({
  title,
  description,
  retryLabel,
  onRetry,
}: UnavailableProps) {
  return (
    <div className="p-4">
      <div role="alert">
        <p className="font-semibold">{title}</p>
        <p className="mt-1 mb-3 text-ink-muted">{description}</p>
      </div>
      <RetryButton label={retryLabel} onClick={onRetry} />
    </div>
  );
}
