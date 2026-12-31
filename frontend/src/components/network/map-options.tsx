import { TWO_KINDS, type Coloring } from "@/components/network/network-map";
import { ROAD_GROUPS, type RoadGroup } from "@/lib/network";

const COLORINGS: { key: Coloring; label: string }[] = [
  { key: "class", label: "Road class" },
  { key: "speed", label: "Speed source" },
  { key: "routing", label: "Routing" },
];

export function ColoringSwitch({
  value,
  onChange,
}: {
  value: Coloring;
  onChange: (value: Coloring) => void;
}) {
  return (
    <div role="group" aria-label="Colour roads by" className="flex gap-3 text-xs">
      {COLORINGS.map(({ key, label }) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className="h-6 cursor-pointer font-medium text-ink-muted underline-offset-4 hover:text-ink aria-pressed:text-ink aria-pressed:underline"
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function Line({ color, dashed = false }: { color: string; dashed?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={`w-5 border-t-[3px] ${dashed ? "border-dashed" : ""}`}
      style={{ borderColor: color }}
    />
  );
}

interface MapLegendProps {
  coloring: Coloring;
  groups: RoadGroup[];
  onGroupsChange: (groups: RoadGroup[]) => void;
}

/** The legend of the road classes, which also shows and hides them. */
export function MapLegend({ coloring, groups, onGroupsChange }: MapLegendProps) {
  const kinds = coloring === "class" ? null : TWO_KINDS[coloring];
  const toggle = (key: RoadGroup) =>
    onGroupsChange(
      groups.includes(key) ? groups.filter((group) => group !== key) : [...groups, key],
    );
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-line px-4 py-2 text-xs">
      <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <legend className="float-left mr-4 font-medium">Show</legend>
        {ROAD_GROUPS.map(({ key, label, color }) => (
          <label key={key} className="flex h-6 cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={groups.includes(key)}
              onChange={() => toggle(key)}
              className="size-3.5 accent-ink"
            />
            {!kinds && <Line color={color} />}
            {label}
          </label>
        ))}
      </fieldset>
      {kinds && (
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1">
          <li className="flex items-center gap-1.5">
            <Line color={kinds.solid.color} />
            {kinds.solid.label}
          </li>
          <li className="flex items-center gap-1.5">
            <Line color={kinds.dashed.color} dashed />
            {kinds.dashed.label}
          </li>
        </ul>
      )}
    </div>
  );
}
