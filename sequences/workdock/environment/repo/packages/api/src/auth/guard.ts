// The permission guard (ADR 0003): every route declares config.permission, a key of the
// permission map, or config.public. Signed-in callers need the permission in the route's
// workspace.
import type { FastifyReply, FastifyRequest } from "fastify";
import { AppError, can } from "@workdock/shared";

declare module "fastify" {
  interface FastifyContextConfig {
    permission?: string;
    public?: boolean;
    extension?: string;
  }
}

export async function guard(request: FastifyRequest, _reply: FastifyReply): Promise<void> {
  const config = request.routeOptions.config;
  if (config.public) return;
  if (!request.session) throw new AppError("unauthenticated", 401);
  if (!request.member) throw new AppError("not_found", 404);
  if (!config.permission || !can(request.member.role, config.permission)) throw new AppError("forbidden", 403);
}
