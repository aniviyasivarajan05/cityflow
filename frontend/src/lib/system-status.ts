import type { Status } from "@/components/status-label";
import type { Services, ServiceStatus } from "@/lib/api";
import type { RequestState } from "@/lib/use-request";

export interface SystemReport {
  overall: Status;
  components: { name: string; status: Status }[];
}

const CHECKING: Status = { tone: "unknown", label: "Checking" };
const UNKNOWN: Status = { tone: "unknown", label: "Unknown" };
const OPERATIONAL: Status = { tone: "success", label: "Operational" };
const UNAVAILABLE: Status = { tone: "danger", label: "Unavailable" };
const DEGRADED: Status = { tone: "warning", label: "Degraded" };
const CONNECTED: Status = { tone: "success", label: "Connected" };
const NOT_CONNECTED: Status = { tone: "danger", label: "Not connected" };

function report(
  overall: Status,
  api: Status,
  postgres: Status,
  redis: Status,
): SystemReport {
  return {
    overall,
    components: [
      { name: "API", status: api },
      { name: "PostgreSQL", status: postgres },
      { name: "Redis", status: redis },
    ],
  };
}

/** Earlier results are not kept, because no answer means the API is down now. */
export const isApiUnreachable = (state: RequestState<unknown>) =>
  state.status === "error" || (state.status === "success" && state.stale);

const describe = ({ status }: ServiceStatus) =>
  status === "up" ? CONNECTED : NOT_CONNECTED;

export function getSystemReport(
  state: RequestState<Services | null>,
): SystemReport {
  if (state.status === "loading") {
    return report(CHECKING, CHECKING, CHECKING, CHECKING);
  }
  if (state.status === "error" || state.stale) {
    return report(UNAVAILABLE, UNAVAILABLE, UNKNOWN, UNKNOWN);
  }
  if (!state.data) return report(DEGRADED, OPERATIONAL, UNKNOWN, UNKNOWN);

  const { postgres, redis } = state.data;
  const healthy = postgres.status === "up" && redis.status === "up";
  return report(
    healthy ? OPERATIONAL : DEGRADED,
    OPERATIONAL,
    describe(postgres),
    describe(redis),
  );
}
