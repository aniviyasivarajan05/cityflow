"use client";

import { useEffect, useState } from "react";
import { formatClock, formatDate, getZoneLabel } from "@/lib/format";

/** Rendered only after the city has loaded, so never during server rendering. */
export function LocalTime({ timeZone }: { timeZone: string }) {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  return (
    <div className="shrink-0 leading-tight">
      <p className="font-medium">
        <span className="sr-only">Local time </span>
        {formatClock(now, timeZone)}
      </p>
      <p className="text-xs text-ink-muted">
        <span className="max-sm:hidden">{formatDate(now, timeZone)}, </span>
        {getZoneLabel(now, timeZone)}
      </p>
    </div>
  );
}
