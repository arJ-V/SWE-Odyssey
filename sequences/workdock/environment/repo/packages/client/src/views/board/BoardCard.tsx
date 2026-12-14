// One card of the board: a task's title, its labels, assignee and comment count. The card keeps the
// task list's names (convention C5): a checkbox "Done: <title>" in a list "Tasks". "Open <title>"
// opens the task in the drawer; "Select task <title>" adds it to the selection. A card the person
// may change can be dragged to the other column.
import { forwardRef, type DragEvent, type MouseEvent } from "react";
import type { Task } from "@workdock/shared";
import { t } from "../../i18n";
import { initials } from "../tasks/meta";

export interface CardProps {
  task: Task;
  assignee: string | null;
  comments: number;
  canWrite: boolean;
  selected: boolean;
  cursor: boolean;
  open: boolean;
  moving: boolean;
  onOpen: () => void;
  onCursor: () => void;
  onSelect: (event: MouseEvent | null) => void;
  onToggleDone: (done: boolean) => void;
  onDragStart: (event: DragEvent) => void;
  onDragEnd: () => void;
}

export const BoardCard = forwardRef<HTMLLIElement, CardProps>(function BoardCard(props, ref) {
  const { task, assignee, comments, canWrite, selected, cursor, open, moving } = props;
  const classes = ["card", task.state === "done" ? "done" : "", selected ? "selected" : "", cursor ? "cursor" : "",
    open ? "open" : "", moving ? "moving" : ""].filter(Boolean).join(" ");
  return (
    <li
      ref={ref}
      className={classes}
      data-task-id={task.id}
      tabIndex={cursor ? 0 : -1}
      draggable={canWrite && !moving}
      aria-busy={moving || undefined}
      onFocus={props.onCursor}
      onClick={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.shiftKey || event.metaKey || event.ctrlKey) props.onSelect(event);
        else props.onCursor();
      }}
      onDoubleClick={(event) => {
        if (event.target === event.currentTarget) props.onOpen();
      }}
      onDragStart={props.onDragStart}
      onDragEnd={props.onDragEnd}
    >
      <div className="card-head">
        {canWrite && (
          <input
            type="checkbox"
            className="card-select"
            aria-label={t("board.card.select", { title: task.title })}
            checked={selected}
            onChange={() => props.onSelect(null)}
            onClick={(event) => {
              if (event.shiftKey) {
                event.preventDefault();
                props.onSelect(event);
              }
            }}
          />
        )}
        <input
          type="checkbox"
          aria-label={t("board.card.done", { title: task.title })}
          checked={task.state === "done"}
          disabled={!canWrite || moving}
          onChange={(event) => props.onToggleDone(event.target.checked)}
        />
        <button type="button" className="card-title" aria-label={t("board.card.open", { title: task.title })} onClick={props.onOpen}>
          {task.title}
        </button>
      </div>
      <div className="card-meta">
        {(task.labels ?? []).map((label) => (
          <span key={label.id} className="label" style={{ borderColor: label.color }}>
            {label.name}
          </span>
        ))}
        <span className="spacer" />
        {comments > 0 && (
          <span className="card-comments" title={t("board.card.comments", { count: comments })}>
            {t("board.card.comments", { count: comments })}
          </span>
        )}
        {assignee && (
          <span className="avatar" title={t("board.card.assignee", { name: assignee })} aria-label={t("board.card.assignee", { name: assignee })}>
            {initials(assignee)}
          </span>
        )}
        {moving && <span className="muted">{t("board.card.moving")}</span>}
      </div>
    </li>
  );
});
