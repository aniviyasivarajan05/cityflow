"use client";

import { useEffect, useState } from "react";

export type RequestState<T> =
  | { status: "loading" }
  | { status: "error" }
  | { status: "success"; data: T };

/** `request` must be a stable reference, because a new one triggers a new call. */
export function useRequest<T>(request: () => Promise<T>) {
  const [state, setState] = useState<RequestState<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    request().then(
      (data) => active && setState({ status: "success", data }),
      () => active && setState({ status: "error" }),
    );
    return () => {
      active = false;
    };
  }, [request, attempt]);

  function retry() {
    setState({ status: "loading" });
    setAttempt((current) => current + 1);
  }

  return { state, retry };
}
