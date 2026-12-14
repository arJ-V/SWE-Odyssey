// Empty, loading and error states, one look for every view that uses them. A state is a region of
// its view, never a page of its own: the view's heading and tools stay where they are.
import { useEffect, useState, type ReactNode } from "react";
import type { Family } from "../../cache/keys";
import { store } from "../../cache/store";
import { t } from "../../i18n";
import { describeError, retryable } from "./describeError";

/** Shown while something loads, after a short delay so that fast answers do not flash. */
export function Loading({ label, delayMs = 250 }: { label?: string; delayMs?: number }) {
  const [shown, setShown] = useState(delayMs === 0);
  useEffect(() => {
    if (delayMs === 0) return;
    const timer = window.setTimeout(() => setShown(true), delayMs);
    return () => window.clearTimeout(timer);
  }, [delayMs]);
  if (!shown) return null;
  return (
    <p className="state state-loading muted" aria-busy="true">
      {label ?? t("common.loading")}
    </p>
  );
}

/** Nothing to show: what this place is for and, when there is one, what to do next. */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="state state-empty">
      <p className="state-title">{title}</p>
      {children && <div className="state-body muted">{children}</div>}
      {action && <div className="state-action">{action}</div>}
    </div>
  );
}

/**
 * A read that failed. With `families`, "Try again" refetches the active queries of those key
 * families in the workspace (the house cache's own refetch, ADR 0004); it is offered only when
 * trying again can help, not for a refusal.
 */
export function ErrorState({
  error,
  ws,
  families,
  title,
}: {
  error: unknown;
  ws: string | null;
  families?: readonly Family[];
  title?: string;
}) {
  const [pending, setPending] = useState(false);
  const canRetry = Boolean(families?.length) && retryable(error);
  async function retry() {
    if (!families) return;
    setPending(true);
    try {
      await store.invalidate(families, ws);
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="state state-error" role="alert">
      <p className="state-title">{title ?? t("state.error.title")}</p>
      <p className="state-body">{describeError(error)}</p>
      {canRetry && (
        <div className="state-action">
          <button type="button" onClick={() => void retry()} disabled={pending}>
            {t("common.retry")}
          </button>
        </div>
      )}
    </div>
  );
}
