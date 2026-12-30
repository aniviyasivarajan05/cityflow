const STEPS = [1, 2, 5, 10, 20];
const MAX_INTERVALS = 4;
const MARGIN = 0.5;

/** Whole-number ticks that leave space above the highest and below the lowest value. */
export function getPaddedTicks(values: (number | null)[]): number[] | undefined {
  const known = values.filter((value) => value !== null);
  if (known.length === 0) return undefined;

  const lowest = Math.min(...known) - MARGIN;
  const highest = Math.max(...known) + MARGIN;
  for (const step of STEPS) {
    const first = Math.floor(lowest / step);
    const last = Math.ceil(highest / step);
    if (last - first <= MAX_INTERVALS) {
      return Array.from(
        { length: last - first + 1 },
        (_, index) => (first + index) * step,
      );
    }
  }
  return undefined;
}
