import {
  ArrowUp,
  Ban,
  CornerUpLeft,
  CornerUpRight,
  Flag,
  LogOut,
  Navigation,
  RotateCw,
  Undo2,
  type LucideIcon,
} from "lucide-react";
import { formatDistance, type Route, type RouteStep } from "@/lib/routes";

const ICONS: Record<RouteStep["kind"], LucideIcon> = {
  depart: Navigation,
  continue: ArrowUp,
  left: CornerUpLeft,
  right: CornerUpRight,
  u_turn: Undo2,
  roundabout: RotateCw,
  exit: LogOut,
  arrive: Flag,
};

interface DirectionsProps {
  route: Route;
  /** Roads of the start and destination, which cannot be closed. */
  fixed: number[];
  onShow: (step: RouteStep) => void;
  onClose: (id: number, name: string) => void;
}

export function Directions({ route, fixed, onShow, onClose }: DirectionsProps) {
  return (
    <ol className="lg:max-h-[28rem] lg:overflow-y-auto">
      {route.steps.map((step, index) => {
        const Icon = ICONS[step.kind];
        const { segment_id: id } = step;
        return (
          <li
            key={index}
            className="flex items-start gap-2 border-b border-line pr-2 last:border-b-0"
          >
            <button
              type="button"
              onClick={() => onShow(step)}
              className="flex min-w-0 flex-1 cursor-pointer items-start gap-3 py-2 pl-4 text-left -outline-offset-2 hover:bg-page"
            >
              <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" strokeWidth={1.5} />
              <span className="min-w-0 flex-1">{step.instruction}</span>
              {step.distance_m > 0 && (
                <span className="whitespace-nowrap text-ink-muted">
                  {formatDistance(step.distance_m)}
                </span>
              )}
            </button>
            {id !== null && !fixed.includes(id) ? (
              <button
                type="button"
                aria-label={`Close ${step.road ?? "this unnamed road"}, step ${index + 1}`}
                title="Close this road"
                onClick={() => onClose(id, step.road ?? "Unnamed road")}
                className="mt-0.5 flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-ink-muted hover:bg-page hover:text-ink"
              >
                <Ban aria-hidden="true" className="size-4" strokeWidth={1.5} />
              </button>
            ) : (
              <span className="w-8 shrink-0" />
            )}
          </li>
        );
      })}
    </ol>
  );
}
