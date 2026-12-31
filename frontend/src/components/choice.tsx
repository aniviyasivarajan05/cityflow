interface ChoiceProps<T extends string> {
  label: string;
  options: readonly { key: T; label: string; disabled?: boolean }[];
  value: T;
  onChange: (value: T) => void;
}

/** A row of buttons of which one is active. */
export function Choice<T extends string>({ label, options, value, onChange }: ChoiceProps<T>) {
  return (
    <div
      role="group"
      aria-label={label}
      className="flex w-full overflow-hidden rounded-md border border-line"
    >
      {options.map((option) => (
        <button
          key={option.key}
          type="button"
          aria-pressed={value === option.key}
          disabled={option.disabled}
          onClick={() => onChange(option.key)}
          className="h-8 flex-1 cursor-pointer border-l border-line px-2 whitespace-nowrap -outline-offset-2 first:border-l-0 hover:bg-page disabled:cursor-default disabled:text-ink-muted disabled:opacity-60 aria-pressed:bg-ink aria-pressed:font-medium aria-pressed:text-white"
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
