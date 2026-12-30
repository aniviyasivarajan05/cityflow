import { useId, type ReactNode } from "react";

interface PanelProps {
  title: string;
  children: ReactNode;
}

export function Panel({ title, children }: PanelProps) {
  const titleId = useId();

  return (
    <section
      aria-labelledby={titleId}
      className="rounded-lg border border-slate-200 bg-white p-6"
    >
      <h2 id={titleId} className="text-sm font-semibold text-slate-600">
        {title}
      </h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}
