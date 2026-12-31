"use client";

import { useRef, useState } from "react";
import {
  changeStatus,
  STATUSES,
  type AlertDetails,
  type Status,
} from "@/lib/alerts";
import { ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

const ACTIONS: Record<Status, string> = {
  confirmed: "Confirm",
  dismissed: "Dismiss",
  closed: "Close",
  new: "Set back to new",
};
const NOTE_LENGTH = 500;

interface StatusFormProps {
  details: AlertDetails;
  /** True while another alert is being loaded. */
  waiting: boolean;
  /** Receives the alert after the change. */
  onChanged: (details: AlertDetails) => void;
  /** Loads the alert again after a refused change. */
  onReload: () => void;
}

export function StatusForm({ details, waiting, onChanged, onReload }: StatusFormProps) {
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const result = useRef<HTMLParagraphElement>(null);

  async function send(status: Status) {
    if (sending || waiting) return;
    setSending(true);
    setProblem(null);
    setDone(null);
    try {
      const changed = await changeStatus(details.id, details.status, status, note);
      setNote("");
      setDone(`The status is now ${STATUSES[changed.status].toLowerCase()}.`);
      onChanged(changed);
      // The pressed button disappears, which would send keyboard users to the top of the page.
      result.current?.focus({ preventScroll: true });
    } catch (error) {
      if (error instanceof ApiError) {
        setProblem(`${error.message.replace(/\.$/, "")}.`);
        onReload();
      } else {
        setProblem("The status could not be changed. Try again.");
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="border-t border-line px-4 py-3">
      <h3 className="font-semibold">
        Status: <span className="font-normal">{STATUSES[details.status]}</span>
      </h3>
      <label className="mt-2 block text-xs text-ink-muted">
        Note for the next change (optional)
        <textarea
          rows={2}
          value={note}
          maxLength={NOTE_LENGTH}
          onChange={(event) => setNote(event.target.value)}
          className="mt-1 block w-full rounded-md border border-line bg-white px-2 py-1 text-sm text-ink"
        />
      </label>
      <div role="group" aria-label="Change the status" className="mt-2 flex flex-wrap gap-2">
        {(Object.keys(ACTIONS) as Status[])
          .filter((status) => status !== details.status)
          .map((status) => (
            <button
              key={status}
              type="button"
              // Stays focusable, so keyboard users keep their place.
              aria-disabled={sending || waiting}
              onClick={() => send(status)}
              className="h-8 cursor-pointer rounded-md border border-line bg-white px-3 font-medium hover:bg-page aria-disabled:cursor-default aria-disabled:opacity-60"
            >
              {ACTIONS[status]}
            </button>
          ))}
      </div>
      <p ref={result} role="status" tabIndex={-1} className="mt-2 text-xs outline-none">
        {done}
      </p>
      {problem && (
        <p role="alert" className="text-xs text-danger">
          {problem}
        </p>
      )}
      <h4 className="mt-2 text-xs font-medium">History</h4>
      {details.history.length === 0 ? (
        <p className="text-xs text-ink-muted">The status has not been changed yet.</p>
      ) : (
        <ol aria-label="History of the status" className="mt-1 space-y-1 text-xs">
          {details.history.map((change) => (
            <li key={`${change.changed_at} ${change.to_status}`} className="break-words">
              <span className="text-ink-muted">{formatDateTime(change.changed_at)}:</span>{" "}
              {STATUSES[change.from_status]} to {STATUSES[change.to_status].toLowerCase()}
              {change.note && <span className="block pl-3">“{change.note}”</span>}
            </li>
          ))}
        </ol>
      )}
      <p className="mt-2 text-xs text-ink-muted">
        There are no user accounts, so the history does not show who made a change.
      </p>
    </div>
  );
}
