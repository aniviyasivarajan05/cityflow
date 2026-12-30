"use client";

import { useTimeZone } from "@/components/city-provider";
import { ExternalLink } from "@/components/external-link";
import { StatusLabel } from "@/components/status-label";
import type { LiveData } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

interface SourceNoteProps {
  data: LiveData;
  /** Describes how the values were produced. */
  kind: string;
  stale: boolean;
}

export function SourceNote({ data, kind, stale }: SourceNoteProps) {
  const timeZone = useTimeZone();

  return (
    <div className="border-t border-line px-4 py-2 text-xs text-ink-muted">
      <div role="status" className="text-ink">
        {stale && (
          <p className="mb-1">
            <StatusLabel tone="warning" label="Out of date, refresh failed" />
          </p>
        )}
      </div>
      <p>
        {kind},{" "}
        <ExternalLink href={data.source.url}>{data.source.name}</ExternalLink>.
        Updated{" "}
        <time dateTime={data.updated_at}>
          {formatDateTime(data.updated_at, timeZone)}
        </time>
      </p>
    </div>
  );
}
