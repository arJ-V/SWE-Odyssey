// The task drawer: one task of the project page, opened by `?task=<id>` (a card, the list's
// discussion button, an Inbox or search link), beside the list or the board. Region "Task details":
// the title (and "Rename task"), its state ("Mark done" / "Reopen"), the assignee, its labels, the
// discussion (while the comments extension is on) and its history (for roles that read the log).
//
// The drawer shows the task as the project's task list in the cache has it, and changes it through
// ./tasks/writes: what it shows after a change is the task the API answered with.
//
// Keyboard (catalog scope "drawer"): Escape closes, j/k go to the next and previous task, e
// renames, d marks done or reopens, a assigns to me, m goes to the comment box.
import { useEffect, useId, useRef } from "react";
import { can, type Label, type Me, type Task, type TaskPatch } from "@workdock/shared";
import { membershipOf } from "../auth/useMe";
import { extensionOn } from "../extensions/enabled";
import { t } from "../i18n";
import { focusField, useShortcuts, type Bindings } from "../shortcuts";
import { Discussion } from "./comments/Discussion";
import { LabelPicker } from "./drawer/LabelPicker";
import { TaskHistory } from "./drawer/TaskHistory";
import { TitleEditor, type TitleEditorHandle } from "./drawer/TitleEditor";
import { ErrorBoundary } from "./states/ErrorBoundary";
import { shortReason } from "./states/describeError";
import { EmptyState, Loading } from "./states/States";
import { closeTask, openTask, TASK_PARAM, useOpenTask } from "./tasks/links";
import { nameOf, usePeople } from "./tasks/meta";
import { useTaskLabel, useUpdateTasks, type UpdateOutcome } from "./tasks/writes";
import { toast } from "./Toasts";

export interface DrawerProps {
  ws: string;
  me: Me;
  /** The project's tasks, in the order the page shows them (for next and previous). */
  tasks: Task[];
  /** Whether the project's task list has loaded (a task not in it then is really not there). */
  loaded: boolean;
  canWrite: boolean;
}

/** Scrolls to the comment a link points at once the discussion has rendered it, and marks it. */
function useLinkedComment(commentId: string | null, taskId: string | undefined) {
  useEffect(() => {
    if (!commentId || !taskId) return;
    let tries = 0;
    const timer = window.setInterval(() => {
      const element = document.getElementById(`comment-${commentId}`);
      if (element) {
        element.classList.add("linked");
        element.scrollIntoView({ block: "center" });
      }
      if (element || ++tries > 30) window.clearInterval(timer);
    }, 100);
    return () => window.clearInterval(timer);
  }, [commentId, taskId]);
}

function Drawer({ ws, me, tasks, loaded, canWrite }: DrawerProps) {
  const { taskId, commentId } = useOpenTask();
  const list = tasks.filter(Boolean);
  const index = list.findIndex((task) => task.id === taskId);
  const task = index >= 0 ? list[index] : undefined;
  const role = membershipOf(me, ws)?.role;
  const writable = canWrite && can(role, "tasks.write");
  const people = usePeople(ws);
  const update = useUpdateTasks(ws);
  const label = useTaskLabel(ws);
  const title = useRef<TitleEditorHandle>(null);
  const headingId = useId();
  const comments = extensionOn(me, ws, "comments");
  const labels = extensionOn(me, ws, "labels");

  useLinkedComment(commentId, task?.id);

  // A newly opened task is announced by moving focus to its title.
  useEffect(() => {
    if (task) document.getElementById(headingId)?.focus({ preventScroll: true });
  }, [task?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  function close() {
    const opened = taskId;
    closeTask();
    // Back to the card or row the task was opened from, when it is still there.
    if (opened) window.setTimeout(() => document.querySelector<HTMLElement>(`[data-task-id="${CSS.escape(opened)}"]`)?.focus(), 0);
  }

  function go(delta: number): boolean {
    if (index < 0 || list.length === 0) return false;
    const next = list[(index + delta + list.length) % list.length];
    if (next.id === taskId) return false;
    openTask(next.id);
    return true;
  }

  async function change(patch: TaskPatch, done: (task: Task) => string): Promise<boolean> {
    if (!task) return false;
    let outcome: UpdateOutcome;
    try {
      outcome = await update.run({ ids: [task.id], patch });
    } catch (error) {
      toast(t("drawer.failed", { title: task.title, reason: shortReason(error) }));
      return false;
    }
    if (outcome.failed.length > 0) {
      toast(t("drawer.failed", { title: task.title, reason: outcome.failed[0].code.replace(/_/g, " ") }));
      return false;
    }
    toast(done(outcome.updated[0] ?? task));
    return true;
  }

  const toggle = () =>
    task &&
    change({ state: task.state === "done" ? "open" : "done" }, (changed) =>
      t(task.state === "done" ? "drawer.saved.state.open" : "drawer.saved.state.done", { title: changed.title ?? task.title }),
    );

  const assign = (userId: string | null) =>
    task &&
    change({ assigneeId: userId }, () =>
      userId
        ? t("drawer.saved.assignee", { title: task.title, name: nameOf(people, userId) ?? t("common.someone") })
        : t("drawer.saved.unassigned", { title: task.title }),
    );

  async function toggleLabel(which: Label, on: boolean) {
    if (!task) return;
    try {
      await label.run({ taskId: task.id, labelId: which.id, on });
      toast(t(on ? "drawer.saved.label.on" : "drawer.saved.label.off", { title: task.title, label: which.name }));
    } catch (error) {
      toast(t("drawer.failed", { title: task.title, reason: shortReason(error) }));
    }
  }

  async function copyLink() {
    if (!task) return;
    const url = new URL(window.location.pathname, window.location.origin);
    url.searchParams.set(TASK_PARAM, task.id);
    try {
      await navigator.clipboard.writeText(url.toString());
      toast(t("drawer.copied", { title: task.title }));
    } catch {
      window.prompt(t("drawer.copyLink"), url.toString());
    }
  }

  const bindings: Bindings = {
    "drawer.close": () => close(),
    "drawer.next": () => go(1),
    "drawer.previous": () => go(-1),
  };
  if (task && writable) {
    bindings["drawer.rename"] = () => title.current?.edit();
    bindings["drawer.toggle"] = () => void toggle();
    bindings["drawer.assignMe"] = () => {
      if (task.assigneeId === me.id) return false;
      void assign(me.id);
    };
  }
  if (task && comments && can(role, "comments.write")) bindings["drawer.comment"] = () => focusField("Comment");
  useShortcuts("drawer", bindings, Boolean(taskId));

  if (!taskId) return null;

  return (
    <aside className="drawer" aria-label={t("drawer.label")}>
      <header className="drawer-head">
        {index >= 0 && <span className="muted">{t("drawer.position", { index: index + 1, count: list.length })}</span>}
        <span className="spacer" />
        <button type="button" aria-label={t("drawer.previous")} title={t("drawer.previous")} disabled={list.length < 2 || index < 0} onClick={() => go(-1)}>
          ↑
        </button>
        <button type="button" aria-label={t("drawer.next")} title={t("drawer.next")} disabled={list.length < 2 || index < 0} onClick={() => go(1)}>
          ↓
        </button>
        {task && (
          <button type="button" onClick={() => void copyLink()}>
            {t("drawer.copyLink")}
          </button>
        )}
        <button type="button" aria-label={t("drawer.close")} title={t("drawer.close")} onClick={close}>
          ×
        </button>
      </header>
      {!task && !loaded && <Loading />}
      {!task && loaded && <EmptyState title={t("drawer.missing.title")}>{t("drawer.missing.body")}</EmptyState>}
      {task && (
        <>
          <TitleEditor
            ref={title}
            task={task}
            canWrite={writable}
            pending={update.pending}
            headingId={headingId}
            onSave={(text) => change({ title: text }, (changed) => t("drawer.saved.title", { title: changed.title ?? text }))}
          />
          <dl className="drawer-fields">
            <dt>{t("drawer.state")}</dt>
            <dd>
              <span className={`state-badge ${task.state}`}>{t(task.state === "done" ? "drawer.state.done" : "drawer.state.open")}</span>{" "}
              {writable && (
                <button type="button" disabled={update.pending} onClick={() => void toggle()}>
                  {t(task.state === "done" ? "drawer.reopen" : "drawer.markDone")}
                </button>
              )}
            </dd>
            <dt>{t("drawer.assignee")}</dt>
            <dd>
              {writable ? (
                <>
                  <select
                    aria-label={t("drawer.assignee")}
                    value={task.assigneeId ?? ""}
                    disabled={update.pending}
                    onChange={(event) => void assign(event.target.value || null)}
                  >
                    <option value="">{t("common.unassigned")}</option>
                    {/* An assignee who left the workspace stays shown until someone changes it. */}
                    {task.assigneeId && !people.byId.has(task.assigneeId) && <option value={task.assigneeId}>{t("common.someone")}</option>}
                    {people.list.map((person) => (
                      <option key={person.userId} value={person.userId}>
                        {person.name}
                      </option>
                    ))}
                  </select>{" "}
                  {task.assigneeId !== me.id && (
                    <button type="button" disabled={update.pending} onClick={() => void assign(me.id)}>
                      {t("drawer.assignMe")}
                    </button>
                  )}
                </>
              ) : (
                <span>{nameOf(people, task.assigneeId) ?? t("common.unassigned")}</span>
              )}
            </dd>
            {labels && (
              <>
                <dt>{t("drawer.labels")}</dt>
                <dd>
                  <LabelPicker ws={ws} me={me} task={task} canWrite={writable} pending={label.pending} onToggle={(which, on) => void toggleLabel(which, on)} />
                </dd>
              </>
            )}
          </dl>
          {comments && <Discussion key={task.id} ws={ws} me={me} task={task} />}
          {can(role, "activity.read") && <TaskHistory ws={ws} task={task} people={(userId) => nameOf(people, userId)} />}
        </>
      )}
    </aside>
  );
}

export function TaskDrawer(props: DrawerProps) {
  const { taskId } = useOpenTask();
  if (!taskId) return null;
  return (
    <ErrorBoundary name="task drawer" resetKey={taskId}>
      <Drawer {...props} />
    </ErrorBoundary>
  );
}
