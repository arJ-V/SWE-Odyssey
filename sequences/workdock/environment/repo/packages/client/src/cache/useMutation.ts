import { useCallback, useState } from "react";
import { useRoute } from "../router";
import type { Family, QueryKey } from "./keys";
import { store } from "./store";

export interface MutationOptions<A, R> {
  request: (args: A) => Promise<R>;
  /** The key families this write changes list membership of (ADR 0004). */
  invalidates: readonly Family[];
  /** A list query the answer is added to at once, before the refetch. */
  append?: (result: R, args: A) => QueryKey | null;
}

/** A write: its answer goes into the store, then the families it invalidates are refetched. */
export function useMutation<A, R>(options: MutationOptions<A, R>) {
  const { ws } = useRoute();
  const [pending, setPending] = useState(false);
  const run = useCallback(
    async (args: A): Promise<R> => {
      setPending(true);
      try {
        const result = await options.request(args);
        store.ingest(result);
        const target = options.append?.(result, args);
        if (target) store.append(target, result);
        await store.invalidate(options.invalidates, ws);
        return result;
      } finally {
        setPending(false);
      }
    },
    [options, ws],
  );
  return { run, pending };
}
