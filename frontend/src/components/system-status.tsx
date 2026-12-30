"use client";

import { ChevronDown } from "lucide-react";
import { RetryButton } from "@/components/request-state";
import { StatusLabel } from "@/components/status-label";
import { getServices } from "@/lib/api";
import { SYSTEM_STATUS_REFRESH_MS } from "@/lib/refresh";
import { getSystemReport, isApiUnreachable } from "@/lib/system-status";
import { useRequest } from "@/lib/use-request";

const DETAILS_ID = "system-status-details";

export function SystemStatus() {
  const { state, retry } = useRequest(getServices, SYSTEM_STATUS_REFRESH_MS);
  const { overall, components } = getSystemReport(state);

  return (
    <>
      <button
        type="button"
        popoverTarget={DETAILS_ID}
        className="flex h-8 shrink-0 cursor-pointer items-center gap-2 rounded-md border border-line px-2 hover:bg-page"
      >
        <span className="sr-only">System status: </span>
        <StatusLabel {...overall} />
        <ChevronDown
          aria-hidden="true"
          className="size-4 text-ink-muted"
          strokeWidth={1.5}
        />
      </button>
      {/* A native popover closes on Escape or an outside click and returns focus. */}
      <div
        id={DETAILS_ID}
        popover="auto"
        role="group"
        aria-label="System status details"
        className="inset-auto top-12 right-4 m-0 w-72 rounded-md border border-line bg-white p-4 text-ink shadow-sm"
      >
        <h2 className="font-semibold">System status</h2>
        <dl className="my-2">
          {components.map(({ name, status }) => (
            <div
              key={name}
              className="flex justify-between border-b border-line py-2"
            >
              <dt>{name}</dt>
              <dd>
                <StatusLabel {...status} />
              </dd>
            </div>
          ))}
        </dl>
        {isApiUnreachable(state) && (
          <p className="mb-3 text-ink-muted">
            The CityFlow API did not respond. Check that the backend is running.
          </p>
        )}
        <RetryButton label="Check again" onClick={retry} />
      </div>
    </>
  );
}
