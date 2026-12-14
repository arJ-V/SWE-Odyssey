// The session hook, added at the root of the app: every request. It reads the `wd_session`
// cookie and, for routes under /api/w/:ws, resolves the workspace against the person's access as
// stored in their session (C6: not a member, 404). It sets request.session, request.workspace,
// request.member and request.extensions; the guard and the extension host read them.
import type { FastifyReply, FastifyRequest } from "fastify";
import { AppError, type Member, type Workspace } from "@workdock/shared";
import { loadSession, type Session } from "../db/sessions.js";
import { workspaceBySlug } from "../db/tenant.js";
import { extensionIds } from "../extensions/host.js";

export const SESSION_COOKIE = "wd_session";

declare module "fastify" {
  interface FastifyRequest {
    session: Session | null;
    sessionToken: string | null;
    workspace: Workspace | null;
    member: Member | null;
    extensions: string[] | null;
  }
}

export async function sessionHook(request: FastifyRequest, _reply: FastifyReply): Promise<void> {
  const token = request.cookies?.[SESSION_COOKIE];
  if (token) {
    request.session = await loadSession(token);
    request.sessionToken = request.session ? token : null;
  }
  const slug = (request.params as { ws?: string } | undefined)?.ws;
  if (slug === undefined || !request.session) return;
  const workspace = await workspaceBySlug(slug);
  const access = workspace ? request.session.context[workspace.id] : undefined;
  if (!workspace || !access) throw new AppError("not_found", 404);
  request.workspace = workspace;
  request.member = { userId: request.session.userId, role: access.role };
  request.extensions = extensionIds().filter((id) => !access.disabled.includes(id));
}
