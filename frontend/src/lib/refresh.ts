/** Equal to the backend cache duration, since refreshing sooner returns the same data. */
export const LIVE_DATA_REFRESH_MS =
  Number(process.env.NEXT_PUBLIC_LIVE_DATA_REFRESH_SECONDS ?? 900) * 1000;

export const SYSTEM_STATUS_REFRESH_MS = 60_000;
