import { ROUTE_STYLES } from "@/lib/routes";

/** The line of a route as drawn on the map. */
export function RouteLine({ index }: { index: number }) {
  const { color, dash } = ROUTE_STYLES[index];
  return (
    <svg aria-hidden="true" viewBox="0 0 28 4" className="h-1 w-7 shrink-0">
      <path
        d="M0 2h28"
        stroke={color}
        strokeWidth={4}
        strokeDasharray={dash?.map((part) => part * 4).join(" ")}
      />
    </svg>
  );
}
