// A task is opened in the drawer by its project page's address with `?task=<id>`, and a comment of
// it with `&comment=<id>`: the links the Inbox and search make (notificationText.ts, searchApi.ts)
// open the drawer the same way. Opening a task adds a history entry, so Back closes it again;
// moving to the next task and closing replace the entry.
import { navigate, useRoute } from "../../router";

export const TASK_PARAM = "task";
export const COMMENT_PARAM = "comment";

/** The task the address opens, and the comment it points at. */
export function useOpenTask(): { taskId: string | null; commentId: string | null } {
  const route = useRoute();
  return { taskId: route.query.get(TASK_PARAM), commentId: route.query.get(COMMENT_PARAM) };
}

function withTask(taskId: string | null): string {
  const url = new URL(window.location.href);
  url.searchParams.delete(COMMENT_PARAM);
  if (taskId) url.searchParams.set(TASK_PARAM, taskId);
  else url.searchParams.delete(TASK_PARAM);
  return url.pathname + url.search;
}

/** Opens a task in the drawer (replacing the open one, if any). */
export function openTask(taskId: string): void {
  const open = new URLSearchParams(window.location.search).get(TASK_PARAM);
  if (open === taskId) return;
  navigate(withTask(taskId), open !== null);
}

/** Closes the drawer. */
export function closeTask(): void {
  if (new URLSearchParams(window.location.search).get(TASK_PARAM) === null) return;
  navigate(withTask(null), true);
}

/** The address of a task on its project page, absolute, for "Copy link". */
export function taskUrl(ws: string, projectKey: string, taskId: string): string {
  const path = `/w/${encodeURIComponent(ws)}/p/${encodeURIComponent(projectKey)}?${TASK_PARAM}=${encodeURIComponent(taskId)}`;
  return new URL(path, window.location.origin).toString();
}
