import type { ScaleStep } from "@/lib/analytics";

export type LevelKey = "severe" | "congested" | "slow" | "free";

export interface Level {
  key: LevelKey;
  label: string;
  /** Start of the level as a share of the free-flow speed. */
  from_ratio: number;
  basis: "analysed" | "assumed";
  reason: string;
}

/** Slowest first, from the file that all parts of CityFlow share. */
export const LEVELS: Level[] = JSON.parse(
  process.env.NEXT_PUBLIC_CONGESTION_LEVELS ?? '{"levels": []}',
).levels;

/** How the levels look. Slower ones are also drawn wider, so colour is not the only sign. */
const STYLES: Record<LevelKey, { color: string; width: number }> = {
  severe: { color: "var(--color-scale-5)", width: 7 },
  congested: { color: "var(--color-scale-4)", width: 5.5 },
  slow: { color: "var(--color-scale-3)", width: 4 },
  free: { color: "var(--color-scale-2)", width: 3 },
};
/** The large level of free traffic has a second shade, which is not a level of its own. */
const LIGHT_FREE = { from: 0.95, color: "var(--color-scale-1)", width: 2.5 };

const toPercent = (ratio: number) => Math.round(ratio * 100);

/** For example "50 to 70%". */
function describeRange(from: number, to: number | undefined): string {
  if (from === 0 && to !== undefined) return `below ${toPercent(to)}%`;
  return to === undefined
    ? `${toPercent(from)}% or more`
    : `${toPercent(from)} to ${toPercent(to)}%`;
}

export interface LevelStep extends ScaleStep {
  key: LevelKey;
  width: number;
}

/** Speed as a share of the free-flow speed, slowest first. */
export const RATIO_STEPS: LevelStep[] = [
  ...LEVELS.map(({ key, from_ratio }) => ({ key, from: from_ratio, ...STYLES[key] })),
  { key: "free" as const, ...LIGHT_FREE },
].map((step, index, steps) => ({
  ...step,
  label: `${getLevelLabel(step.key)}, ${describeRange(step.from, steps[index + 1]?.from)}`,
}));

export function getLevelLabel(key: LevelKey): string {
  return LEVELS.find((level) => level.key === key)?.label ?? key;
}

/** The name of the level at a share of the free-flow speed. */
export const getLevelName = (ratio: number): string =>
  (LEVELS.findLast(({ from_ratio }) => ratio >= from_ratio) ?? LEVELS[0]).label;
