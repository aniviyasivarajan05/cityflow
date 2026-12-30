"use client";

import { useTimeZone } from "@/components/city-provider";
import { ExternalLink } from "@/components/external-link";
import type { LiveData } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

interface SourceNoteProps {
  data: LiveData;
  kind: "Modelled values" | "Modelled forecast";
}

export function SourceNote({ data, kind }: SourceNoteProps) {
  const timeZone = useTimeZone();

  return (
    <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">
      {kind},{" "}
      <ExternalLink href={data.source.url}>{data.source.name}</ExternalLink>.
      Updated{" "}
      <time dateTime={data.updated_at}>
        {formatDateTime(data.updated_at, timeZone)}
      </time>
    </p>
  );
}
