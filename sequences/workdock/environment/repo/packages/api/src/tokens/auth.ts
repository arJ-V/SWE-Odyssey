// API tokens on the request path (docs/adr/0009-api-tokens.md), registered at the root of the app
// with fastify-plugin, before the session hook:
//
//   onRequest   the token hook. A request under /api/w/<slug>/ that carries
//               `Authorization: Bearer wdp_...` and no `wd_session` cookie is authenticated by its
//               token, which must belong to that workspace and be neither revoked nor expired
//               (401 unauthenticated otherwise), and whose scopes must hold the route's permission
//               (403 forbidden otherwise). The request then gets a session of the token's owner
//               holding the token's workspace only, with the access the token was made with, so the
//               session hook, the guard and the extension host treat it like any signed-in request.
//               Elsewhere (/api/me, /api/health, ...) a bearer is not a credential and is not read.
//   onResponse  the access log: every token request, and every request to a command or an extension
//               route, with how it was authenticated and its status (`access_log`).
import fp from "fastify-plugin";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { AppError } from "@workdock/shared";
import { SESSION_COOKIE } from "../auth/session.js";
import { tenant, workspaceBySlug } from "../db/tenant.js";
import * as tokens from "../repos/tokens.js";
import { bearerOf, hashOf, isBearer } from "./bearer.js";

/** What the request knows about the token it was made with. */
export interface TokenAuth {
  id: string;
  prefix: string;
  scopes: string[];
  workspaceId: string;
  userId: string;
}

declare module "fastify" {
  interface FastifyRequest {
    /** The API token the request was authenticated with; null for a session or no credential. */
    token: TokenAuth | null;
  }
}

/** Routes whose every request is logged, however it was authenticated: commands and extensions. */
const LOGGED = /^\/api\/w\/:ws\/(cmd|ext)\//;
const USER_AGENT_LENGTH = 200;

/** Whether a token whose scopes are `scopes` may call a route that needs `permission`. */
export function scopesAllow(scopes: readonly string[], permission: string | undefined): boolean {
  return permission !== undefined && scopes.includes(permission);
}

export async function tokenHook(request: FastifyRequest, _reply: FastifyReply): Promise<void> {
  const bearer = bearerOf(request.headers.authorization);
  if (bearer === null || request.is404) return;
  // The browser's requests carry their session; a bearer beside a session cookie is not read.
  if (request.cookies?.[SESSION_COOKIE]) return;
  const slug = (request.params as { ws?: string } | undefined)?.ws;
  if (slug === undefined) return;
  if (!isBearer(bearer)) throw new AppError("unauthenticated", 401);
  const workspace = await workspaceBySlug(slug);
  // A token is a credential in its own workspace only: anywhere else it is no credential at all.
  const found = workspace ? await tokens.authenticate(tenant(workspace.id, ""), hashOf(bearer)) : null;
  if (!workspace || !found) throw new AppError("unauthenticated", 401);
  request.token = { id: found.id, prefix: found.prefix, scopes: found.scopes, workspaceId: workspace.id, userId: found.userId };
  const config = request.routeOptions.config ?? {};
  if (!config.public && !scopesAllow(found.scopes, config.permission)) throw new AppError("forbidden", 403);
  // A session of the token's owner, in the token's workspace, with the access the token was made with.
  const access = { role: found.role, disabled: found.disabled };
  const session = {
    userId: found.userId,
    email: found.email,
    displayName: found.displayName,
    context: { [workspace.id]: access },
  };
  request.session = session;
}

/** The access log, after the answer: failures to write it are logged, never answered. */
export async function logAccess(request: FastifyRequest, reply: FastifyReply): Promise<void> {
  const route = request.routeOptions.url ?? "";
  // A token request refused for its scopes never reached the session hook: its token says who.
  const ctx = request.workspace && request.member
    ? tenant(request.workspace.id, request.member.userId)
    : request.token
      ? tenant(request.token.workspaceId, request.token.userId)
      : null;
  if (!ctx || (!request.token && !LOGGED.test(route))) return;
  try {
    await tokens.logAccess(ctx, {
      auth: request.token ? "token" : "session",
      tokenId: request.token?.id ?? null,
      method: request.method,
      route,
      path: request.url.split("?")[0],
      status: reply.statusCode,
      userAgent: request.headers["user-agent"]?.slice(0, USER_AGENT_LENGTH) ?? null,
    });
    if (request.token) await tokens.touch(ctx, request.token.id);
  } catch (error) {
    request.log.warn({ err: error }, "access log not written");
  }
}

/** The token hook and the access log, for the whole app (every scope). */
export const tokenAuth = fp(
  async function apiTokens(app: FastifyInstance) {
    app.decorateRequest("token", null);
    app.addHook("onRequest", tokenHook);
    app.addHook("onResponse", logAccess);
  },
  { name: "workdock-api-tokens" },
);
