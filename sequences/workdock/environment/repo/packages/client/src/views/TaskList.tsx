// A project's tasks, as a list or as a board, and the task drawer beside them.
//
// The list: a list named "Tasks"; each row has a checkbox named "Done: <title>" (convention C5).
// While the comments extension is on, each row has a "Discussion of <title>" button with the
// task's comment count, which opens the task in the drawer with its discussion. The board is
// ./BoardView. Either way the drawer (./TaskDrawer) opens the task the address names (`?task=<id>`).
import { useState, type FormEvent } from "react";
import type { Task } from "@workdock/shared";
import { http } from "../api/http";
import { useMe } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useMutation } from "../cache/useMutation";
import { useQuery } from "../cache/useQuery";
import { extensionOn } from "../extensions/enabled";
import { BoardView } from "./BoardView";
import { TaskDrawer } from "./TaskDrawer";
import { closeTask, openTask, useOpenTask } from "./tasks/links";
import { useCommentCounts } from "./tasks/meta";

function commentsLabel(count: number | undefined): string {
  if (!count) return "Discuss";
  return count === 1 ? "1 comment" : `${count} comments`;
}

interface TaskListProps {
  ws: string;
  projectId: string;
  tasks: Task[];
  canWrite: boolean;
  label?: string;
  layout?: "list" | "board";
}

export function TaskList(props: TaskListProps) {
  const me = useMe();
  // The project page's own query of the project's tasks (same key): whether the list has loaded.
  const listed = useQuery(keys.tasksByProject(props.ws, props.projectId), () =>
    http.get<Task[]>(`/api/w/${props.ws}/projects/${props.projectId}/tasks`),
  );
  return (
    <>
      {props.layout === "board" ? <BoardView {...props} /> : <TaskRows {...props} />}
      {me.data && (
        <TaskDrawer ws={props.ws} me={me.data} tasks={props.tasks} loaded={listed.status !== "loading"} canWrite={props.canWrite} />
      )}
    </>
  );
}

function TaskRows({ ws, projectId, tasks, canWrite, label = "Tasks" }: TaskListProps) {
  const [title, setTitle] = useState("");
  const me = useMe();
  const comments = extensionOn(me.data, ws, "comments");
  const countOf = useCommentCounts(ws, projectId, me.data);
  const { taskId: open } = useOpenTask();
  const create = useMutation({
    request: (input: { title: string }) => http.post<Task>(`/api/w/${ws}/projects/${projectId}/tasks`, input),
    invalidates: ["tasks.byProject", "projects.detail"],
    append: () => keys.tasksByProject(ws, projectId),
  });
  const tick = useMutation({
    request: (input: { id: string; state: Task["state"] }) =>
      http.patch<Task>(`/api/w/${ws}/tasks/${input.id}`, { state: input.state }),
    invalidates: ["tasks.mine", "projects.detail"],
  });

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!title.trim()) return;
    await create.run({ title: title.trim() });
    setTitle("");
  }

  return (
    <div className="tasks">
      {canWrite && (
        <form onSubmit={add} className="new-task">
          <input aria-label="New task title" placeholder="New task" value={title} onChange={(e) => setTitle(e.target.value)} />
          <button type="submit" disabled={create.pending}>
            Add task
          </button>
        </form>
      )}
      <ul aria-label={label}>
        {tasks.map((task, index) =>
          task ? (
            <li key={`${task.id}-${index}`} data-task-id={task.id} className={task.state === "done" ? "done" : undefined}>
              <input
                type="checkbox"
                aria-label={`Done: ${task.title}`}
                checked={task.state === "done"}
                disabled={!canWrite}
                onChange={(event) => void tick.run({ id: task.id, state: event.target.checked ? "done" : "open" })}
              />
              <span className="title">{task.title}</span>
              {(task.labels ?? []).map((label) => (
                <span key={label.id} className="label" style={{ borderColor: label.color }}>
                  {label.name}
                </span>
              ))}
              {comments && (
                <button
                  type="button"
                  className="discuss"
                  aria-label={`Discussion of ${task.title}`}
                  aria-expanded={open === task.id}
                  onClick={() => (open === task.id ? closeTask() : openTask(task.id))}
                >
                  {commentsLabel(countOf.get(task.id))}
                </button>
              )}
            </li>
          ) : null,
        )}
      </ul>
    </div>
  );
}
