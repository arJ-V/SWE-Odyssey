// One column of the board: a region named by its state ("Open", "Done") with a heading, a count,
// the list "Tasks" of its cards and, while something is dragged over it, the drop hint. The Open
// column has the new-task field (convention C5: textbox "New task title", button "Add task").
import { useState, type DragEvent, type FormEvent, type ReactNode } from "react";
import { t } from "../../i18n";
import { EmptyState } from "../states/States";
import type { Column } from "./columns";
import { carriesCards, droppedIds } from "./dnd";

function NewTask({ onCreate, pending }: { onCreate: (title: string) => Promise<boolean>; pending: boolean }) {
  const [title, setTitle] = useState("");
  async function add(event: FormEvent) {
    event.preventDefault();
    const text = title.trim();
    if (!text) return;
    if (await onCreate(text)) setTitle("");
  }
  return (
    <form onSubmit={add} className="new-task">
      <input aria-label="New task title" placeholder="New task" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      <button type="submit" disabled={pending}>
        Add task
      </button>
    </form>
  );
}

export function BoardColumn({
  column,
  filtered,
  canWrite,
  creating,
  onCreate,
  onDropCards,
  children,
}: {
  column: Column;
  filtered: boolean;
  canWrite: boolean;
  creating: boolean;
  onCreate: (title: string) => Promise<boolean>;
  onDropCards: (ids: string[]) => void;
  children: ReactNode;
}) {
  const [over, setOver] = useState(0);
  const title = t(column.title);
  const hidden = column.all.length - column.shown.length;

  function enter(event: DragEvent) {
    if (!canWrite || !carriesCards(event)) return;
    event.preventDefault();
    setOver((n) => n + 1);
  }
  function overColumn(event: DragEvent) {
    if (!canWrite || !carriesCards(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  }
  function drop(event: DragEvent) {
    setOver(0);
    if (!canWrite || !carriesCards(event)) return;
    event.preventDefault();
    const ids = droppedIds(event);
    if (ids.length > 0) onDropCards(ids);
  }

  return (
    <section
      aria-label={title}
      className={over > 0 ? "board-column drop-target" : "board-column"}
      onDragEnter={enter}
      onDragOver={overColumn}
      onDragLeave={() => setOver((n) => Math.max(0, n - 1))}
      onDrop={drop}
    >
      <header className="column-head">
        <h2>{title}</h2>
        <span className="count">{t("board.column.count", { count: column.shown.length })}</span>
        {hidden > 0 && <span className="count muted">{t("board.column.hidden", { count: hidden })}</span>}
      </header>
      {column.state === "open" && canWrite && <NewTask onCreate={onCreate} pending={creating} />}
      <ul aria-label="Tasks" className="cards">
        {children}
      </ul>
      {column.shown.length === 0 && (
        <EmptyState title={filtered && column.all.length > 0 ? t("board.column.empty.filtered") : t(column.empty)} />
      )}
      {over > 0 && <p className="drop-hint">{t("board.column.drop", { column: title })}</p>}
    </section>
  );
}
