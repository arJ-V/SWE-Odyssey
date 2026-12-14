import { AppError, ProjectListQuery, ProjectSchema, Type } from "@workdock/shared";
import type { Api } from "../app.js";
import { tenantOf } from "../extensions/context.js";
import * as projects from "../repos/projects.js";

const Params = Type.Object({ ws: Type.String(), projectId: Type.String() });

export default async function projectRoutes(api: Api) {
  api.get(
    "/api/w/:ws/projects",
    {
      schema: { querystring: ProjectListQuery, response: { 200: Type.Array(ProjectSchema) } },
      config: { permission: "projects.read" },
    },
    async (request) => projects.list(tenantOf(request), request.query.status ?? "active"),
  );

  api.get(
    "/api/w/:ws/projects/:projectId",
    { schema: { params: Params, response: { 200: ProjectSchema } }, config: { permission: "projects.read" } },
    async (request) => {
      const project = await projects.get(tenantOf(request), request.params.projectId);
      if (!project) throw new AppError("not_found", 404);
      return project;
    },
  );
}
