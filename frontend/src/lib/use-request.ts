"use client";

import { useEffect, useState } from "react";

export type RequestState<T> =
  | { status: "loading" }
  | { status: "error" }
  /** `stale` means that the latest refresh failed and `data` is from an earlier one. */
  | { status: "success"; data: T; stale: boolean };

/**
 * Loads data and, when `refreshMs` is given, keeps it current while the page is
 * visible. `request` must be a stable reference, because a new one starts again.
 */
export function useRequest<T>(request: () => Promise<T>, refreshMs?: number) {
  const [state, setState] = useState<RequestState<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    let pending = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load() {
      if (pending) return;
      pending = true;
      clearTimeout(timer);
      try {
        const data = await request();
        if (active) setState({ status: "success", data, stale: false });
      } catch {
        if (active) {
          setState((current) =>
            current.status === "success"
              ? { ...current, stale: true }
              : { status: "error" },
          );
        }
      }
      pending = false;
      // Counted from the response, so the backend cache has expired by then.
      if (active && refreshMs && !document.hidden) {
        timer = setTimeout(load, refreshMs);
      }
    }

    function handleVisibilityChange() {
      if (document.hidden) clearTimeout(timer);
      else load();
    }

    load();
    if (refreshMs) {
      document.addEventListener("visibilitychange", handleVisibilityChange);
    }
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [request, refreshMs, attempt]);

  function retry() {
    setState({ status: "loading" });
    setAttempt((current) => current + 1);
  }

  /** Loads again at once and shows the present data meanwhile. */
  const refresh = () => setAttempt((current) => current + 1);

  return { state, retry, refresh };
}
