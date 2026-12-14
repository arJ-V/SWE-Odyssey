import type { Task } from "@workdock/shared";
import { http } from "../api/http";
import { useMe } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useQuery } from "../cache/useQuery";
import { extensionOn } from "../extensions/enabled";
import { Mentions } from "./comments/Mentions";

export function MyTasks({ ws }: { ws: string }) {
  const me = useMe();
  const tasks = useQuery(keys.tasksMine(ws), () => http.get<Task[]>(`/api/w/${ws}/tasks?assignee=me`));
  const open = (tasks.data ?? []).filter((task) => task && task.state === "open");
  return (
    <section className="page">
      <h1>My tasks</h1>
      <ul aria-label="Tasks">
        {open.map((task) => (
          <li key={task.id}>{task.title}</li>
        ))}
      </ul>
      {tasks.status === "ready" && open.length === 0 && <p className="muted">Nothing open.</p>}
      {extensionOn(me.data, ws, "comments") && <Mentions ws={ws} />}
    </section>
  );
}
