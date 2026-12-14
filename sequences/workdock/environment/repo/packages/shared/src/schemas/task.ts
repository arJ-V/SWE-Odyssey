import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Uuid } from "./common.js";
import { LabelSchema } from "./label.js";

export const TaskState = Type.Union([Type.Literal("open"), Type.Literal("done")]);

export const TaskSchema = Type.Object({
  type: Type.Literal("task"),
  id: Uuid,
  projectId: Uuid,
  title: Type.String(),
  state: TaskState,
  assigneeId: Nullable(Uuid),
  labels: Type.Array(LabelSchema),
});

export const TaskCreateBody = Type.Object(
  {
    title: Type.String({ minLength: 1, maxLength: 200 }),
    assigneeId: Type.Optional(Nullable(Uuid)),
  },
  { additionalProperties: false },
);

export const TaskPatchBody = Type.Object(
  {
    title: Type.Optional(Type.String({ minLength: 1, maxLength: 200 })),
    state: Type.Optional(TaskState),
    assigneeId: Type.Optional(Nullable(Uuid)),
  },
  { additionalProperties: false },
);

export const MyTasksQuery = Type.Object({ assignee: Type.Literal("me") });

export type Task = Static<typeof TaskSchema>;
export type TaskCreate = Static<typeof TaskCreateBody>;
export type TaskPatch = Static<typeof TaskPatchBody>;
