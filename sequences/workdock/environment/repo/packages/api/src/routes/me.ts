import { AppError, MeSchema, type Me } from "@workdock/shared";
import type { Api } from "../app.js";
import { workspacesByIds } from "../db/tenant.js";
import type { Session } from "../db/sessions.js";
import { extensionIds } from "../extensions/host.js";

/** The signed-in person and their access in every workspace, from their session. */
export async function meOf(session: Session): Promise<Me> {
  const workspaces = await workspacesByIds(Object.keys(session.context));
  return {
    type: "me",
    id: session.userId,
    email: session.email,
    displayName: session.displayName,
    memberships: workspaces.map((workspace) => ({
      workspace,
      role: session.context[workspace.id].role,
      extensions: extensionIds().filter((id) => !session.context[workspace.id].disabled.includes(id)),
    })),
  };
}

export default async function meRoutes(api: Api) {
  api.get("/api/me", { schema: { response: { 200: MeSchema } }, config: { public: true } }, async (request) => {
    if (!request.session) throw new AppError("unauthenticated", 401);
    return meOf(request.session);
  });
}
