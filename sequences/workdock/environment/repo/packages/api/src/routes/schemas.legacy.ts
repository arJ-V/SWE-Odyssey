// Response shapes of the first task endpoints, kept for the routes that still answer with them.
import { Nullable, TaskState, Type, Uuid } from "@workdock/shared";

export const TaskRow = Type.Object({
  id: Uuid,
  projectId: Uuid,
  title: Type.String(),
  state: TaskState,
  assigneeId: Nullable(Uuid),
});
