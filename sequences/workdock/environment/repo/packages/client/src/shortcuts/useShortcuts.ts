// Binding shortcuts from a component: while it is mounted (and `enabled`), its handlers form one
// layer of the given scope. Handlers may change on every render; the layer calls the latest ones,
// so it is pushed again only when the set of bound ids changes.
import { useEffect, useRef, useSyncExternalStore } from "react";
import type { Scope, ShortcutId } from "./catalog";
import { layerSnapshot, liveIds, pushLayer, subscribe, typedSoFar, type Bindings, type ShortcutHandler } from "./registry";

export function useShortcuts(scope: Scope, bindings: Bindings, enabled = true): void {
  const latest = useRef(bindings);
  latest.current = bindings;
  const ids = (Object.keys(bindings) as ShortcutId[]).filter((id) => bindings[id]).sort();
  const signature = ids.join(" ");

  useEffect(() => {
    if (!enabled || ids.length === 0) return;
    const layer: Bindings = {};
    for (const id of ids) {
      const call: ShortcutHandler = (event) => latest.current[id]?.(event);
      layer[id] = call;
    }
    return pushLayer(scope, layer);
    // `ids` is described by `signature`.
  }, [scope, enabled, signature]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** The chords typed so far of an unfinished sequence. */
export function useTypedSoFar(): readonly string[] {
  return useSyncExternalStore(subscribe, typedSoFar);
}

/** The ids bound now, recomputed when a layer is pushed or popped. */
export function useLiveIds(): Set<ShortcutId> {
  const snapshot = useSyncExternalStore(subscribe, layerSnapshot);
  const memo = useRef<{ snapshot: readonly unknown[]; ids: Set<ShortcutId> } | null>(null);
  if (!memo.current || memo.current.snapshot !== snapshot) memo.current = { snapshot, ids: liveIds() };
  return memo.current.ids;
}
