import {
  formatAlertDay,
  formatAlertTimes,
  KINDS,
  PAGE_SIZE,
  STATUSES,
  type AlertList as List,
} from "@/lib/alerts";
import { SeverityMark } from "@/components/incidents/severity-mark";

interface AlertListProps {
  list: List;
  selected: string | null;
  onSelect: (id: string) => void;
  onPage: (offset: number) => void;
}

const pageButton =
  "h-8 cursor-pointer rounded-md border border-line bg-white px-3 font-medium hover:bg-page disabled:cursor-default disabled:opacity-60";

export function AlertList({ list, selected, onSelect, onPage }: AlertListProps) {
  const { alerts, total, offset, time_zone } = list;
  return (
    <>
      <ul aria-label="Alerts" className="flex-1">
        {alerts.map((alert) => (
          <li key={alert.id} className="border-b border-line">
            <button
              type="button"
              aria-pressed={alert.id === selected}
              onClick={() => onSelect(alert.id)}
              className="block w-full cursor-pointer border-l-2 border-transparent px-4 py-2 text-left -outline-offset-2 hover:bg-page aria-pressed:border-brand aria-pressed:bg-page"
            >
              <span className="flex items-baseline justify-between gap-3">
                <span className="font-semibold">{KINDS[alert.kind]}</span>
                <span className="text-xs">
                  <SeverityMark severity={alert.severity} />
                </span>
              </span>
              <span className="block break-words">{alert.place}</span>
              <span className="flex flex-wrap justify-between gap-x-3 text-xs text-ink-muted">
                <span>
                  {formatAlertDay(alert, time_zone)}, {formatAlertTimes(alert, time_zone)}
                </span>
                <span className="font-medium">
                  {STATUSES[alert.status]}
                  {alert.outdated && ", outdated"}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <nav
        aria-label="Pages of alerts"
        className="flex items-center justify-between gap-3 px-4 py-2 text-xs"
      >
        <button
          type="button"
          className={pageButton}
          disabled={offset === 0}
          onClick={() => onPage(Math.max(offset - PAGE_SIZE, 0))}
        >
          Previous
        </button>
        <p role="status">
          {offset + 1} to {offset + alerts.length} of {total.toLocaleString("en")}
        </p>
        <button
          type="button"
          className={pageButton}
          disabled={offset + alerts.length >= total}
          onClick={() => onPage(offset + PAGE_SIZE)}
        >
          Next
        </button>
      </nav>
    </>
  );
}
