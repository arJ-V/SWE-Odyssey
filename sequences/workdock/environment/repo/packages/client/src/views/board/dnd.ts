// Drag and drop between the board's columns, with the browser's own drag and drop. A drag carries
// the ids of the cards it moves (the selection, when the dragged card is selected) in a type of its
// own, so a drop from anywhere else (a file, text from another page) is not taken for cards, and
// the titles as plain text for anything outside the board.
import type { DragEvent } from "react";

export const CARD_TYPE = "application/x-workdock-tasks";

/** Starts dragging cards: `ids` in the board's order, `titles` for other drop targets. */
export function startDrag(event: DragEvent, ids: readonly string[], titles: readonly string[]): void {
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData(CARD_TYPE, JSON.stringify(ids));
  event.dataTransfer.setData("text/plain", titles.join("\n"));
}

/** Whether a drag over a column carries cards (the data itself is readable only on drop). */
export function carriesCards(event: DragEvent): boolean {
  return Array.from(event.dataTransfer.types).includes(CARD_TYPE);
}

/** The card ids a drop carries, or none when it carries something else. */
export function droppedIds(event: DragEvent): string[] {
  const raw = event.dataTransfer.getData(CARD_TYPE);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === "string") : [];
  } catch {
    return [];
  }
}

/** The cards a drag of `taskId` moves: the whole selection when the card is in it, else the card. */
export function dragSet(taskId: string, selected: readonly string[], order: readonly string[]): string[] {
  if (!selected.includes(taskId)) return [taskId];
  return order.filter((id) => selected.includes(id));
}
