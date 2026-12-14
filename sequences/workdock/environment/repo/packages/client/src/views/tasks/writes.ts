// The writes the board and the task drawer make to tasks, through the house cache (ADR 0004).
//
// A task write answers with the task. The store takes the answer in (useMutation's ingest): the
// cached copy of `task:<id>` is replaced, so the card moves to its column, the drawer shows the new
// title and the list ticks, without refetching the project's tasks. What a write declares in
// `invalidates` is only the lists whose membership it changes: My tasks (open tasks assigned to the
// person), the project's open count, the activity log, and for labels what the labels manifest
// declares for its commands. A write that answered with something other than the task would leave
// every one of those views showing the old task until the page is loaded again.
import type { Task, TaskPatch } from "@workdock/shared";
import { ApiError, http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useMutation } from "../../cache/useMutation";

export interface Failure {
  id: string;
  code: string;
}

export interface UpdateOutcome {
  updated: Task[];
  failed: Failure[];
}

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : "network";
}

/** Changes one or more tasks the same way (`PATCH /api/w/:ws/tasks/:taskId` for each, one at a
 * time, so each change is recorded on its own in the activity log). A refused task does not stop
 * the others; the outcome says which were changed and which were not. */
export function useUpdateTasks(ws: string) {
  return useMutation({
    request: async (input: { ids: readonly string[]; patch: TaskPatch }): Promise<UpdateOutcome> => {
      const updated: Task[] = [];
      const failed: Failure[] = [];
      for (const id of input.ids) {
        try {
          updated.push(await http.patch<Task>(`/api/w/${ws}/tasks/${encodeURIComponent(id)}`, input.patch));
        } catch (error) {
          failed.push({ id, code: codeOf(error) });
        }
      }
      return { updated, failed };
    },
    invalidates: ["tasks.mine", "projects.detail", "activity.list"],
  });
}

/** Creates a task in a project (`POST /api/w/:ws/projects/:projectId/tasks`); the answer is added
 * to the end of the project's task list at once, before the refetch. */
export function useCreateTask(ws: string, projectId: string) {
  return useMutation({
    request: (input: { title: string; assigneeId?: string | null }) =>
      http.post<Task>(`/api/w/${ws}/projects/${projectId}/tasks`, input),
    invalidates: ["tasks.byProject", "projects.detail", "activity.list"],
    append: () => keys.tasksByProject(ws, projectId),
  });
}

/** Puts a label on a task or takes it off: the labels extension's commands `labels.attach` and
 * `labels.detach` (both answer with the task), as the palette runs them. */
export function useTaskLabel(ws: string) {
  return useMutation({
    request: (input: { taskId: string; labelId: string; on: boolean }) =>
      http.post<Task>(`/api/w/${ws}/cmd/labels.${input.on ? "attach" : "detach"}`, {
        args: { taskId: input.taskId, labelId: input.labelId },
      }),
    invalidates: ["tasks.byProject", "tasks.mine", "activity.list"],
  });
}
