"use client";

import { Panel } from "@/components/panel";
import { ErrorMessage, LoadingMessage } from "@/components/request-message";
import { getHealth } from "@/lib/api";
import { useRequest } from "@/lib/use-request";

export function ApiStatusPanel() {
  const { state, retry } = useRequest(getHealth);

  return (
    <Panel title="API status">
      {state.status === "loading" && (
        <LoadingMessage>Checking the API…</LoadingMessage>
      )}
      {state.status === "error" && (
        <ErrorMessage
          title="Unavailable"
          description="The CityFlow API did not respond. Check that the backend is running."
          retryLabel="Check again"
          onRetry={retry}
        />
      )}
      {state.status === "success" && (
        <div role="status">
          <p className="text-xl font-semibold text-teal-800">Operational</p>
          <p className="mt-1 text-slate-700">
            The CityFlow API is responding to requests.
          </p>
        </div>
      )}
    </Panel>
  );
}
