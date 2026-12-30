interface LoadingMessageProps {
  children: string;
}

export function LoadingMessage({ children }: LoadingMessageProps) {
  return (
    <p role="status" className="text-slate-600">
      {children}
    </p>
  );
}

interface ErrorMessageProps {
  title: string;
  description: string;
  retryLabel: string;
  onRetry: () => void;
}

export function ErrorMessage({
  title,
  description,
  retryLabel,
  onRetry,
}: ErrorMessageProps) {
  return (
    <div>
      <div role="alert">
        <p className="text-xl font-semibold text-red-800">{title}</p>
        <p className="mt-1 text-slate-700">{description}</p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 rounded-md border border-slate-400 px-3 py-1.5 text-sm font-medium text-slate-900 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-800"
      >
        {retryLabel}
      </button>
    </div>
  );
}
