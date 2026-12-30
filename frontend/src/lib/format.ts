export function formatNumber(value: number): string {
  return value.toLocaleString("en", { maximumFractionDigits: 1 });
}

/* An undefined time zone means the visitor's own. */
function format(
  time: Date | string,
  timeZone: string | undefined,
  options: Intl.DateTimeFormatOptions,
): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone, ...options }).format(
    new Date(time),
  );
}

const CLOCK = { hour: "2-digit", minute: "2-digit" } as const;

export const formatClock = (time: Date | string, timeZone?: string) =>
  format(time, timeZone, CLOCK);

export const formatDate = (time: Date | string, timeZone?: string) =>
  format(time, timeZone, { weekday: "short", day: "numeric", month: "short" });

export const formatDateTime = (time: Date | string, timeZone?: string) =>
  format(time, timeZone, {
    day: "numeric",
    month: "short",
    ...CLOCK,
    timeZoneName: "short",
  });

export function getZoneLabel(time: Date | string, timeZone?: string): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone,
    timeZoneName: "short",
  }).formatToParts(new Date(time));
  return parts.find(({ type }) => type === "timeZoneName")?.value ?? "";
}
