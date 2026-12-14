import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";
import { keyId, type QueryKey } from "./keys";
import { store, type QueryState } from "./store";

export interface QueryResult<T> {
  status: QueryState["status"];
  data: T | undefined;
  error: unknown;
}

/**
 * Subscribes a component to a query. The snapshot (and `select` of it) is computed once per
 * version of the query, so React sees the same object until the data changes.
 */
export function useQuery<T, S = T>(
  key: QueryKey,
  fetcher: () => Promise<T>,
  options: { select?: (data: T) => S } = {},
): QueryResult<S> {
  const id = keyId(key);
  const selectRef = useRef(options.select);
  selectRef.current = options.select;
  const memo = useRef<{ id: string; version: number; value: QueryResult<S> } | null>(null);

  // The fetcher of the render that first watches this key: it is the one that fetches this key.
  useEffect(() => store.watch(key, fetcher), [id]); // eslint-disable-line react-hooks/exhaustive-deps

  const snapshot = useCallback((): QueryResult<S> => {
    const version = store.version(id);
    if (memo.current && memo.current.id === id && memo.current.version === version) return memo.current.value;
    const state = store.read(id);
    const select = selectRef.current;
    const data = state.data === undefined ? undefined : select ? select(state.data as T) : (state.data as S);
    const value = { status: state.status, data, error: state.error };
    memo.current = { id, version, value };
    return value;
  }, [id]);

  return useSyncExternalStore(store.subscribe, snapshot);
}
