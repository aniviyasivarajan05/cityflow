/** A route leaving a main road. `app/icon.svg` is the same mark as a favicon. */
export function LogoMark() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className="size-6 shrink-0">
      <rect width="32" height="32" rx="6" className="fill-brand" />
      <path
        d="M11 27V5M11 21L22 12V5"
        className="fill-none stroke-white"
        strokeWidth="4"
      />
    </svg>
  );
}
