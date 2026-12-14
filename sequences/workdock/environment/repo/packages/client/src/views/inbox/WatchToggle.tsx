// Watching the open project: a toggle button "Watch project" (pressed while the person watches it),
// with how many people watch it. Watchers hear when someone else archives or restores the project.
import type { Project } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { useProjectWatch, useSetWatch } from "./inboxApi";

export function WatchToggle({ ws, projectKey }: { ws: string; projectKey: string }) {
  // The project page's own query (same key, same answer): the id is known once the page has it.
  const project = useQuery(keys.projectDetail(ws, projectKey), () =>
    http.get<Project>(`/api/w/${ws}/projects/${encodeURIComponent(projectKey)}`),
  );
  const id = project.data?.id;
  const watch = useProjectWatch(ws, id);
  const setWatch = useSetWatch(ws);
  if (!id || !watch.data) return null;
  const { watching, watchers } = watch.data;
  const others = watching ? watchers - 1 : watchers;
  const title = watching
    ? `You hear when someone archives or restores ${project.data!.name}${others ? `; ${others} other${others === 1 ? "" : "s"} too` : ""}`
    : `Hear when someone archives or restores ${project.data!.name}`;
  return (
    <button
      type="button"
      className="watch"
      aria-pressed={watching}
      title={title}
      disabled={setWatch.pending}
      onClick={() => void setWatch.run({ projectId: id, watch: !watching })}
    >
      Watch project
      {watchers > 0 && <span className="count" aria-hidden="true">{watchers}</span>}
    </button>
  );
}
