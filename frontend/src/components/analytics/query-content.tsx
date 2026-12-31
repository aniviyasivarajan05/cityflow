import type { ReactNode } from "react";
import { Loading, Skeleton, Unavailable } from "@/components/request-state";
import type { QueryResult } from "@/lib/use-query";

interface QueryContentProps<T> {
  result: QueryResult<T>;
  /** Names the content in messages, such as "hourly speeds". */
  subject: string;
  /** Matches the height of the content, so the page does not move. */
  skeletonClass: string;
  isEmpty?: (data: T) => boolean;
  emptyText?: string;
  children: (data: T) => ReactNode;
}

/** Shows the loading, error, empty or loaded state of a request. */
export function QueryContent<T>({
  result,
  subject,
  skeletonClass,
  isEmpty,
  emptyText = "No data for the selected dates and days.",
  children,
}: QueryContentProps<T>) {
  if (result.status === "loading") {
    return (
      <Loading label={`Loading ${subject}…`}>
        <Skeleton className={skeletonClass} />
      </Loading>
    );
  }
  if (result.status === "error") {
    return (
      <Unavailable
        title="Data unavailable"
        description={`The ${subject} could not be loaded.`}
        retryLabel={`Reload ${subject}`}
        onRetry={result.retry}
      />
    );
  }
  return (
    <div
      aria-busy={result.refreshing}
      className={`flex min-w-0 flex-1 flex-col transition-opacity ${result.refreshing ? "opacity-50" : ""}`}
    >
      {isEmpty?.(result.data) ? (
        <p className="p-4 text-ink-muted">{emptyText}</p>
      ) : (
        children(result.data)
      )}
    </div>
  );
}
