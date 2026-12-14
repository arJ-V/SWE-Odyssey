// The board's columns: one per task state, in the order work moves (Open, then Done). A card is in
// the column of its task's `state`; within a column, cards keep the order the API lists the
// project's tasks in. Filters hide cards but never move them.
import type { Task } from "@workdock/shared";
import type { MessageId } from "../../i18n";

export interface ColumnDef {
  state: Task["state"];
  title: MessageId;
  empty: MessageId;
}

export const COLUMNS: readonly ColumnDef[] = [
  { state: "open", title: "board.column.open", empty: "board.column.empty.open" },
  { state: "done", title: "board.column.done", empty: "board.column.empty.done" },
];

export interface Column extends ColumnDef {
  /** Every task in this state. */
  all: Task[];
  /** The tasks the filters show, in order. */
  shown: Task[];
}

/** The project's tasks laid out in columns. Rows without a task (a list the cache is still filling)
 * are skipped; a task with a state no column has is not shown. */
export function layout(tasks: readonly (Task | null | undefined)[], visible: (task: Task) => boolean): Column[] {
  return COLUMNS.map((column) => {
    const all = tasks.filter((task): task is Task => Boolean(task) && task!.state === column.state);
    return { ...column, all, shown: all.filter(visible) };
  });
}

/** The column a state belongs to (its index), or -1. */
export function columnOf(state: Task["state"]): number {
  return COLUMNS.findIndex((column) => column.state === state);
}

/** Every shown card in reading order: down the first column, then the next. */
export function readingOrder(columns: readonly Column[]): string[] {
  return columns.flatMap((column) => column.shown.map((task) => task.id));
}

/** Where a card is: its column and its place in that column's shown cards. */
export function positionOf(columns: readonly Column[], taskId: string | null): { column: number; index: number } | null {
  if (!taskId) return null;
  for (let column = 0; column < columns.length; column++) {
    const index = columns[column].shown.findIndex((task) => task.id === taskId);
    if (index >= 0) return { column, index };
  }
  return null;
}

/** The card a move of the keyboard cursor lands on, or null when there is nowhere to go. */
export function step(
  columns: readonly Column[],
  from: string | null,
  direction: "up" | "down" | "left" | "right",
): string | null {
  const at = positionOf(columns, from);
  if (!at) {
    const first = columns.find((column) => column.shown.length > 0);
    return first ? first.shown[0].id : null;
  }
  if (direction === "up" || direction === "down") {
    const cards = columns[at.column].shown;
    const next = at.index + (direction === "down" ? 1 : -1);
    return next >= 0 && next < cards.length ? cards[next].id : null;
  }
  // Left and right go to the nearest column that has cards, at the same height or the last card.
  const delta = direction === "right" ? 1 : -1;
  for (let column = at.column + delta; column >= 0 && column < columns.length; column += delta) {
    const cards = columns[column].shown;
    if (cards.length > 0) return cards[Math.min(at.index, cards.length - 1)].id;
  }
  return null;
}
