// The tasks selected on a project's board, for moving or assigning several at once from the
// selection panel beside the board. One selection per board, kept only while the page is open;
// switching project starts a new one. The array is replaced on every change (never changed in
// place), so components reading it with useSyncExternalStore see a new snapshot only on a change.
//
// This is the board's own selection of tasks. It is not the palette's run context: palette
// commands get the open project (palette/context.ts), and nothing here is offered to them.
import { useSyncExternalStore } from "react";

let board: string | null = null;
let selected: readonly string[] = [];
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Makes `projectId` the board the selection belongs to; a different board starts empty. */
export function useSelectionFor(projectId: string): readonly string[] {
  if (board !== projectId) {
    board = projectId;
    selected = [];
  }
  return useSyncExternalStore(subscribe, () => (board === projectId ? selected : []));
}

export function setSelected(next: readonly string[]): void {
  const unique = [...new Set(next)];
  if (unique.length === selected.length && unique.every((id, i) => id === selected[i])) return;
  selected = unique;
  emit();
}

export function toggleSelected(taskId: string): void {
  setSelected(selected.includes(taskId) ? selected.filter((id) => id !== taskId) : [...selected, taskId]);
}

/** Adds the tasks from the last selected one to `taskId`, in `order` (shift-click). */
export function extendSelection(taskId: string, order: readonly string[]): void {
  const anchor = selected[selected.length - 1];
  const from = anchor ? order.indexOf(anchor) : -1;
  const to = order.indexOf(taskId);
  if (from < 0 || to < 0) {
    toggleSelected(taskId);
    return;
  }
  const [start, end] = from < to ? [from, to] : [to, from];
  setSelected([...selected, ...order.slice(start, end + 1)]);
}

export function clearSelection(): boolean {
  if (selected.length === 0) return false;
  selected = [];
  emit();
  return true;
}

/** Drops selected ids that are no longer on the board (deleted, or filtered out by the person). */
export function keepOnly(visible: ReadonlySet<string>): void {
  const kept = selected.filter((id) => visible.has(id));
  if (kept.length !== selected.length) setSelected(kept);
}
