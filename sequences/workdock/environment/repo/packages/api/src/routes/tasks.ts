import { AppError, MyTasksQuery, TaskCreateBody, TaskPatchBody, TaskSchema, Type } from "@workdock/shared";
import type { Api } from "../app.js";
import { inTransaction } from "../db/tenant.js";
import { tenantOf } from "../extensions/context.js";
import * as activity from "../repos/activity.js";
import * as projects from "../repos/projects.js";
import * as tasks from "../repos/tasks.js";
import { TaskRow } from "./schemas.legacy.js";

const ProjectParams = Type.Object({ ws: Type.String(), projectId: Type.String({ format: "uuid" }) });
const TaskParams = Type.Object({ ws: Type.String(), taskId: Type.String({ format: "uuid" }) });

export default async function taskRoutes(api: Api) {
  api.get(
    "/api/w/:ws/projects/:projectId/tasks",
    { schema: { params: ProjectParams, response: { 200: Type.Array(TaskSchema) } }, config: { permission: "projects.read" } },
    async (request) => tasks.list(tenantOf(request), request.params.projectId),
  );

  api.get(
    "/api/w/:ws/tasks",
    { schema: { querystring: MyTasksQuery, response: { 200: Type.Array(TaskSchema) } }, config: { permission: "projects.read" } },
    async (request) => tasks.assignedTo(tenantOf(request), request.member!.userId),
  );

  api.post(
    "/api/w/:ws/projects/:projectId/tasks",
    {
      schema: { params: ProjectParams, body: TaskCreateBody, response: { 201: TaskRow } },
      config: { permission: "tasks.write" },
    },
    async (request, reply) => {
      const { workspaceId, userId } = tenantOf(request);
      const task = await inTransaction(workspaceId, userId, async (ctx) => {
        const project = await projects.get(ctx, request.params.projectId);
        if (!project) throw new AppError("not_found", 404);
        const created = await tasks.create(ctx, project.id, request.body);
        await activity.record(ctx, { actorId: userId, action: "tasks.create", entity: "task", entityId: created.id,
          before: null, after: created, detail: request.body });
        return created;
      });
      reply.code(201);
      return task;
    },
  );

  api.patch(
    "/api/w/:ws/tasks/:taskId",
    { schema: { params: TaskParams, body: TaskPatchBody, response: { 200: TaskRow } }, config: { permission: "tasks.write" } },
    async (request) => {
      const { workspaceId, userId } = tenantOf(request);
      return inTransaction(workspaceId, userId, async (ctx) => {
        const before = await tasks.get(ctx, request.params.taskId);
        if (!before) throw new AppError("not_found", 404);
        const task = await tasks.update(ctx, before.id, request.body);
        if (!task) throw new AppError("not_found", 404);
        await activity.record(ctx, { actorId: userId, action: "tasks.update", entity: "task", entityId: task.id,
          before, after: task, detail: request.body });
        return task;
      });
    },
  );
}
