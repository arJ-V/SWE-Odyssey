// A project's tasks as a board: a column per state (Open, Done), cards dragged between them, a filter
// bar above and the selection panel beside. Shown by the project page's "Board" tab, which is
// selected first when the workspace's default task view is the board.
//
// Every change goes through the task writes of ./tasks/writes: the card moves when the answer, the
// task, replaces the cached one (ADR 0004). The board keeps no copy of a task's state of its own,
// so the list, the board, the drawer and My tasks always agree.
//
// Keyboard (catalog scope "board"): j/k or the arrows move the cursor, Enter opens the card, x
// selects it, d and u (or Shift with the arrows) move the card or the selection, Escape clears the
// selection.
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { can, type Task } from "@workdock/shared";
import { membershipOf, useMe } from "../auth/useMe";
import { t } from "../i18n";
import { useShortcuts, type Bindings } from "../shortcuts";
import { BoardCard } from "./board/BoardCard";
import { BoardColumn } from "./board/BoardColumn";
import { BoardFilters } from "./board/BoardFilters";
import { columnOf, COLUMNS, layout, readingOrder, step } from "./board/columns";
import { dragSet, startDrag } from "./board/dnd";
import { isActive, matcher, useBoardFilter } from "./board/filters";
import { clearSelection, extendSelection, keepOnly, setSelected, toggleSelected, useSelectionFor } from "./board/selection";
import { SelectionBar } from "./board/SelectionBar";
import { ErrorBoundary } from "./states/ErrorBoundary";
import { ErrorState, Loading } from "./states/States";
import { shortReason } from "./states/describeError";
import { openTask, useOpenTask } from "./tasks/links";
import { nameOf, useCommentCounts, usePeople } from "./tasks/meta";
import { useCreateTask, useUpdateTasks } from "./tasks/writes";
import { toast } from "./Toasts";

export interface BoardProps {
  ws: string;
  projectId: string;
  tasks: Task[];
  canWrite: boolean;
}

function Board({ ws, projectId, tasks, canWrite }: BoardProps) {
  const me = useMe();
  const meId = me.data?.id ?? "";
  const role = membershipOf(me.data, ws)?.role;
  const people = usePeople(ws);
  const comments = useCommentCounts(ws, projectId, me.data);
  const [filter, setFilter] = useBoardFilter(ws, projectId);
  const selected = useSelectionFor(projectId);
  const { taskId: openId } = useOpenTask();
  const update = useUpdateTasks(ws);
  const create = useCreateTask(ws, projectId);
  const [moving, setMoving] = useState<ReadonlySet<string>>(new Set());
  const [cursor, setCursor] = useState<string | null>(null);
  const cards = useRef(new Map<string, HTMLLIElement>());

  const visible = useMemo(() => matcher(filter, meId), [filter, meId]);
  const columns = useMemo(() => layout(tasks, visible), [tasks, visible]);
  const order = useMemo(() => readingOrder(columns), [columns]);
  const byId = useMemo(() => new Map(tasks.filter(Boolean).map((task) => [task.id, task])), [tasks]);

  // A selected card that leaves the board (or the filters) leaves the selection.
  useEffect(() => keepOnly(new Set(order)), [order]);
  // The cursor follows the open task, and stays on the board.
  useEffect(() => {
    if (openId && order.includes(openId)) setCursor(openId);
  }, [openId, order]);
  useEffect(() => {
    if (cursor && !order.includes(cursor)) setCursor(null);
  }, [cursor, order]);

  function focusCard(id: string | null) {
    if (!id) return false;
    setCursor(id);
    cards.current.get(id)?.focus();
    cards.current.get(id)?.scrollIntoView({ block: "nearest" });
    return true;
  }

  async function move(ids: readonly string[], state: Task["state"]) {
    const targets = ids.map((id) => byId.get(id)).filter((task): task is Task => Boolean(task) && task!.state !== state);
    if (targets.length === 0 || !canWrite) return;
    const column = t(COLUMNS[columnOf(state)].title);
    setMoving(new Set(targets.map((task) => task.id)));
    try {
      const outcome = await update.run({ ids: targets.map((task) => task.id), patch: { state } });
      if (outcome.failed.length === 0) {
        toast(t("board.moved", { count: targets.length, title: targets[0].title, column }));
      } else {
        toast(
          t("board.moved.partly", {
            moved: outcome.updated.length,
            count: targets.length,
            column,
            failed: outcome.failed.length,
            reason: outcome.failed[0].code.replace(/_/g, " "),
          }),
        );
      }
    } catch (error) {
      toast(t("drawer.failed", { title: targets[0].title, reason: shortReason(error) }));
    } finally {
      setMoving(new Set());
    }
  }

  async function assignToMe(ids: readonly string[]) {
    const targets = ids.map((id) => byId.get(id)).filter((task): task is Task => Boolean(task) && task!.assigneeId !== meId);
    if (targets.length === 0 || !meId) return;
    try {
      const outcome = await update.run({ ids: targets.map((task) => task.id), patch: { assigneeId: meId } });
      if (outcome.updated.length > 0) toast(t("board.assigned", { count: outcome.updated.length, title: targets[0].title }));
      if (outcome.failed.length > 0) toast(t("drawer.failed", { title: targets[0].title, reason: outcome.failed[0].code.replace(/_/g, " ") }));
    } catch (error) {
      toast(t("drawer.failed", { title: targets[0].title, reason: shortReason(error) }));
    }
  }

  async function createTask(title: string): Promise<boolean> {
    try {
      await create.run({ title });
      return true;
    } catch (error) {
      toast(t("drawer.failed", { title, reason: shortReason(error) }));
      return false;
    }
  }

  /** The cards a keyboard action applies to: the selection when there is one, else the cursor. */
  function targets(): string[] {
    if (selected.length > 0) return order.filter((id) => selected.includes(id));
    return cursor ? [cursor] : [];
  }

  function select(taskId: string, event: MouseEvent | null) {
    if (event?.shiftKey) extendSelection(taskId, order);
    else toggleSelected(taskId);
  }

  const writable = canWrite && can(role, "tasks.write");
  const bindings: Bindings = {
    "board.next": () => focusCard(step(columns, cursor, "down")),
    "board.previous": () => focusCard(step(columns, cursor, "up")),
    "board.left": () => focusCard(step(columns, cursor, "left")),
    "board.right": () => focusCard(step(columns, cursor, "right")),
    "board.open": () => {
      if (!cursor) return false;
      openTask(cursor);
    },
    "board.select": () => {
      if (!cursor || !writable) return false;
      toggleSelected(cursor);
    },
    "board.clear": () => clearSelection(),
  };
  if (writable) {
    bindings["board.toDone"] = () => {
      const ids = targets();
      if (ids.length === 0) return false;
      void move(ids, "done");
    };
    bindings["board.toOpen"] = () => {
      const ids = targets();
      if (ids.length === 0) return false;
      void move(ids, "open");
    };
  }
  useShortcuts("board", bindings);

  const filtered = isActive(filter);
  const chosen = selected.map((id) => byId.get(id)).filter((task): task is Task => Boolean(task));

  return (
    <div className="board-view">
      <BoardFilters ws={ws} me={me.data} people={people.list} filter={filter} onChange={setFilter} />
      <div className="board-main">
        <div className="board">
          {columns.map((column) => (
            <BoardColumn
              key={column.state}
              column={column}
              filtered={filtered}
              canWrite={writable}
              creating={create.pending}
              onCreate={createTask}
              onDropCards={(ids) => void move(ids, column.state)}
            >
              {column.shown.map((task, index) => (
                <BoardCard
                  // A task the cache has not matched to its entity yet can be listed twice.
                  key={`${task.id}-${index}`}
                  ref={(element) => {
                    if (element) cards.current.set(task.id, element);
                    else cards.current.delete(task.id);
                  }}
                  task={task}
                  assignee={nameOf(people, task.assigneeId)}
                  comments={comments.get(task.id) ?? 0}
                  canWrite={writable}
                  selected={selected.includes(task.id)}
                  cursor={cursor === task.id || (cursor === null && order[0] === task.id)}
                  open={openId === task.id}
                  moving={moving.has(task.id)}
                  onOpen={() => openTask(task.id)}
                  onCursor={() => setCursor(task.id)}
                  onSelect={(event) => select(task.id, event)}
                  onToggleDone={(done) => void move([task.id], done ? "done" : "open")}
                  onDragStart={(event) => {
                    const ids = dragSet(task.id, selected, order);
                    startDrag(event, ids, ids.map((id) => byId.get(id)?.title ?? ""));
                  }}
                  onDragEnd={() => undefined}
                />
              ))}
            </BoardColumn>
          ))}
        </div>
        <SelectionBar
          count={chosen.length}
          canWrite={writable}
          pending={update.pending}
          anyOpen={chosen.some((task) => task.state === "open")}
          anyDone={chosen.some((task) => task.state === "done")}
          onMove={(state) => void move(chosen.map((task) => task.id), state)}
          onAssignMe={() => void assignToMe(chosen.map((task) => task.id))}
          onClear={() => setSelected([])}
        />
      </div>
      {people.status === "error" && <ErrorState error={people.error} ws={ws} families={["members.list"]} />}
      {people.status === "loading" && tasks.length === 0 && <Loading />}
      {writable && <p className="muted board-hint">{t("board.dragHint")}</p>}
    </div>
  );
}

export function BoardView(props: BoardProps) {
  return (
    <ErrorBoundary name="board" resetKey={props.projectId}>
      <Board {...props} />
    </ErrorBoundary>
  );
}
