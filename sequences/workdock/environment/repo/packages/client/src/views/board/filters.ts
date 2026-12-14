// The board's filters, per project: whose cards, which label, and words of the title. They are the
// person's view of the board, not data: kept for the browser tab (sessionStorage), so they survive
// switching between List and Board and a reload, and are never sent anywhere.
import { useSyncExternalStore } from "react";
import type { Task } from "@workdock/shared";

export type AssigneeFilter = { kind: "anyone" } | { kind: "me" } | { kind: "nobody" } | { kind: "person"; userId: string };

export interface BoardFilter {
  assignee: AssigneeFilter;
  labelId: string | null;
  text: string;
}

export const NO_FILTER: BoardFilter = { assignee: { kind: "anyone" }, labelId: null, text: "" };

const STORAGE_PREFIX = "workdock.board.filter.";
const filters = new Map<string, BoardFilter>();
const listeners = new Set<() => void>();

function storageKey(ws: string, projectId: string): string {
  return `${STORAGE_PREFIX}${ws}.${projectId}`;
}

function isFilter(value: unknown): value is BoardFilter {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  const assignee = v.assignee as Record<string, unknown> | undefined;
  return (
    typeof v.text === "string" &&
    (v.labelId === null || typeof v.labelId === "string") &&
    typeof assignee === "object" &&
    assignee !== null &&
    ["anyone", "me", "nobody", "person"].includes(String(assignee.kind)) &&
    (assignee.kind !== "person" || typeof assignee.userId === "string")
  );
}

function load(ws: string, projectId: string): BoardFilter {
  try {
    const raw = window.sessionStorage.getItem(storageKey(ws, projectId));
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    return isFilter(parsed) ? parsed : NO_FILTER;
  } catch {
    // Storage can be unavailable (private windows, blocked site data): the board starts unfiltered.
    return NO_FILTER;
  }
}

function save(ws: string, projectId: string, filter: BoardFilter): void {
  try {
    if (isActive(filter)) window.sessionStorage.setItem(storageKey(ws, projectId), JSON.stringify(filter));
    else window.sessionStorage.removeItem(storageKey(ws, projectId));
  } catch {
    // Not kept beyond this page; nothing else depends on it.
  }
}

/** The filter of a project's board. */
export function boardFilter(ws: string, projectId: string): BoardFilter {
  const id = storageKey(ws, projectId);
  let filter = filters.get(id);
  if (!filter) {
    filter = load(ws, projectId);
    filters.set(id, filter);
  }
  return filter;
}

export function setBoardFilter(ws: string, projectId: string, next: BoardFilter): void {
  filters.set(storageKey(ws, projectId), next);
  save(ws, projectId, next);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useBoardFilter(ws: string, projectId: string): [BoardFilter, (next: BoardFilter) => void] {
  const filter = useSyncExternalStore(subscribe, () => boardFilter(ws, projectId));
  return [filter, (next) => setBoardFilter(ws, projectId, next)];
}

/** Whether anything is filtered out. */
export function isActive(filter: BoardFilter): boolean {
  return filter.assignee.kind !== "anyone" || filter.labelId !== null || filter.text.trim() !== "";
}

function words(text: string): string[] {
  return text.toLocaleLowerCase().split(/\s+/).filter(Boolean);
}

/** A predicate for the cards the filter shows; `meId` is the signed-in person. */
export function matcher(filter: BoardFilter, meId: string): (task: Task) => boolean {
  const needles = words(filter.text);
  return (task) => {
    switch (filter.assignee.kind) {
      case "me":
        if (task.assigneeId !== meId) return false;
        break;
      case "nobody":
        if (task.assigneeId) return false;
        break;
      case "person":
        if (task.assigneeId !== filter.assignee.userId) return false;
        break;
      default:
        break;
    }
    if (filter.labelId && !(task.labels ?? []).some((label) => label.id === filter.labelId)) return false;
    if (needles.length > 0) {
      const title = task.title.toLocaleLowerCase();
      if (!needles.every((needle) => title.includes(needle))) return false;
    }
    return true;
  };
}

/** The assignee filter as one select value, and back. */
export function assigneeValue(filter: AssigneeFilter): string {
  return filter.kind === "person" ? `person:${filter.userId}` : filter.kind;
}

export function assigneeFrom(value: string): AssigneeFilter {
  if (value.startsWith("person:")) return { kind: "person", userId: value.slice("person:".length) };
  if (value === "me" || value === "nobody") return { kind: value };
  return { kind: "anyone" };
}
