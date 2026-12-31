"use client";

import { useEffect, useState } from "react";

export type QueryResult<T> = { retry: () => void } & (
  | { status: "loading" }
  | { status: "error"; error: unknown }
  /** `refreshing` means that `data` belongs to the previous query. */
  | { status: "success"; data: T; refreshing: boolean }
);

interface Outcome<T> {
  query: string;
  attempt: number;
  data?: T;
  error?: unknown;
}

/**
 * Loads data for a query and again whenever the query changes. The previous data stays
 * available meanwhile, but not after a failure, because it answers another query.
 * `load` must be a stable reference.
 */
export function useQuery<T>(
  query: string | null,
  load: (query: string) => Promise<T>,
): QueryResult<T> {
  const [outcome, setOutcome] = useState<Outcome<T> | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (query === null) return;
    let active = true;
    load(query).then(
      (data) => active && setOutcome({ query, attempt, data }),
      (error: unknown) => active && setOutcome({ query, attempt, error }),
    );
    return () => {
      active = false;
    };
  }, [query, load, attempt]);

  const retry = () => setAttempt((current) => current + 1);
  const current = outcome?.query === query && outcome.attempt === attempt;
  if (outcome?.data !== undefined) {
    return { status: "success", data: outcome.data, refreshing: !current, retry };
  }
  return outcome && current
    ? { status: "error", error: outcome.error, retry }
    : { status: "loading", retry };
}
