import { WorkspaceParams, WorkspaceSchema } from "@workdock/shared";
import type { Api } from "../app.js";

export default async function workspaceRoutes(api: Api) {
  api.get(
    "/api/w/:ws",
    { schema: { params: WorkspaceParams, response: { 200: WorkspaceSchema } }, config: { permission: "workspace.read" } },
    async (request) => request.workspace!,
  );
}
