// A project: its name, status and open-task count, the "Task view" tablist (List, Board), and the
// "Assigned to me" panel (convention C5).
import { useEffect, useState } from "react";
import { can, type Me, type Project, type Task } from "@workdock/shared";
import { http } from "../api/http";
import { membershipOf } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useQuery } from "../cache/useQuery";
import { cachedSettings, loadSettings } from "../legacy/settings/settingsApi";
import { setPaletteContext } from "../palette/context";
import { TaskList } from "./TaskList";

function useDefaultView(ws: string): "list" | "board" {
  const [view, setView] = useState<"list" | "board">(cachedSettings(ws)?.default_task_view === "board" ? "board" : "list");
  useEffect(() => {
    loadSettings(ws).then((settings) => setView(settings.default_task_view === "board" ? "board" : "list"), () => undefined);
  }, [ws]);
  return view;
}

export function ProjectPage({ ws, projectKey, me }: { ws: string; projectKey: string; me: Me }) {
  const project = useQuery(keys.projectDetail(ws, projectKey), () =>
    http.get<Project>(`/api/w/${ws}/projects/${encodeURIComponent(projectKey)}`),
  );
  const id = project.data?.id;
  const tasks = useQuery(keys.tasksByProject(ws, id ?? "-"), () =>
    id ? http.get<Task[]>(`/api/w/${ws}/projects/${id}/tasks`) : Promise.resolve([]),
  );
  const mine = useQuery(keys.tasksMine(ws), () => http.get<Task[]>(`/api/w/${ws}/tasks?assignee=me`), {
    select: (all: Task[]) => all.filter((task) => task && task.projectId === id),
  });
  const defaultView = useDefaultView(ws);
  const [view, setView] = useState<"list" | "board" | null>(null);
  const shown = view ?? defaultView;
  const membership = membershipOf(me, ws);
  const canWrite = Boolean(membership && can(membership.role, "tasks.write")) && project.data?.status === "active";

  useEffect(() => {
    setPaletteContext({ ws, project: project.data ?? null });
    return () => setPaletteContext({ ws, project: null });
  }, [ws, project.data]);

  if (project.status === "error") return <p className="error">No project {projectKey} here.</p>;
  if (!project.data) return <p className="muted">Loading…</p>;
  const all = (tasks.data ?? []).filter(Boolean);

  return (
    <section className="page project">
      <h1>{project.data.name}</h1>
      <p>
        <span className="key">{project.data.key}</span> ·{" "}
        <span aria-label="Project status">{project.data.status === "archived" ? "Archived" : "Active"}</span> ·{" "}
        <span aria-label="Open tasks">{project.data.openTaskCount} open</span>
      </p>
      <div role="tablist" aria-label="Task view">
        {(["list", "board"] as const).map((v) => (
          <button key={v} role="tab" aria-selected={shown === v} onClick={() => setView(v)}>
            {v === "list" ? "List" : "Board"}
          </button>
        ))}
      </div>
      {shown === "list" ? (
        <TaskList ws={ws} projectId={project.data.id} tasks={all} canWrite={canWrite} />
      ) : (
        <TaskList ws={ws} projectId={project.data.id} tasks={all} canWrite={canWrite} layout="board" />
      )}
      <aside aria-label="Assigned to me" className="panel">
        <h2>Assigned to me</h2>
        <ul>
          {(mine.data ?? []).map((task) => (
            <li key={task.id} className={task.state === "done" ? "done" : undefined}>
              {task.title}
            </li>
          ))}
        </ul>
      </aside>
    </section>
  );
}
