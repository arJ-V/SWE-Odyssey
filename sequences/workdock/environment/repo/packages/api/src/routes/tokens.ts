// API tokens (docs/adr/0009-api-tokens.md): everyone makes, lists, rotates and revokes their own;
// owners and admins see and revoke everyone's in the workspace. A token request never reaches these
// routes: `tokens.*` is not a scope a token can hold. Making, rotating and revoking a token are
// recorded in the activity log (ADR 0007), without the bearer.
import {
  AccessEntrySchema,
  AccessLogQuery,
  AppError,
  ApiTokenSchema,
  TokenCreateBody,
  TokenCreatedSchema,
  TokenListQuery,
  TokenRequestQuery,
  Type,
  can,
  tokenScopes,
} from "@workdock/shared";
import type { FastifyRequest } from "fastify";
import type { Api } from "../app.js";
import { inTransaction, type TenantCtx } from "../db/tenant.js";
import { tenantOf } from "../extensions/context.js";
import { extensionIds } from "../extensions/host.js";
import * as activity from "../repos/activity.js";
import * as tokens from "../repos/tokens.js";
import { newBearer } from "../tokens/bearer.js";

const TokenParams = Type.Object({ ws: Type.String(), tokenId: Type.String({ format: "uuid" }) });
const DAY_MS = 24 * 60 * 60 * 1000;

/** The scopes asked for, deduplicated and sorted; 400 naming those the role cannot give. */
function grantable(role: string, asked: string[]): string[] {
  const allowed = new Set<string>(tokenScopes(role));
  const scopes = [...new Set(asked)].sort();
  const refused = scopes.filter((scope) => !allowed.has(scope));
  if (refused.length > 0) throw new AppError("invalid", 400, { scopes: refused });
  return scopes;
}

/** What a new token keeps of the session that makes it: the role, and the extensions switched off. */
function sessionAccess(request: FastifyRequest) {
  const on = new Set(request.extensions ?? []);
  return { role: request.member!.role, disabled: extensionIds().filter((id) => !on.has(id)) };
}

/** The token, if the caller may see it: their own, or anyone's with tokens.manage. */
async function visibleToken(request: FastifyRequest, ctx: TenantCtx, tokenId: string) {
  const token = await tokens.get(ctx, tokenId);
  if (!token) throw new AppError("not_found", 404);
  if (token.userId !== ctx.userId && !can(request.member!.role, "tokens.manage")) throw new AppError("not_found", 404);
  return token;
}

export default async function tokenRoutes(api: Api) {
  api.get(
    "/api/w/:ws/tokens",
    {
      schema: { querystring: TokenListQuery, response: { 200: Type.Array(ApiTokenSchema) } },
      config: { permission: "tokens.use" },
    },
    async (request) => {
      const ctx = tenantOf(request);
      const everyone = request.query.owner === "all";
      if (everyone && !can(request.member!.role, "tokens.manage")) throw new AppError("forbidden", 403);
      return tokens.list(ctx, { userId: everyone ? null : ctx.userId, inactive: request.query.inactive ?? false });
    },
  );

  // A token gets the scopes asked for, each of which the maker's role must hold, and the access of
  // the session that made it. The bearer is in this answer only.
  api.post(
    "/api/w/:ws/tokens",
    {
      schema: { body: TokenCreateBody, response: { 201: TokenCreatedSchema } },
      config: { permission: "tokens.use" },
    },
    async (request, reply) => {
      const { workspaceId, userId } = tenantOf(request);
      const scopes = grantable(request.member!.role, request.body.scopes);
      const name = request.body.name.trim();
      if (!name) throw new AppError("invalid", 400);
      const { bearer, hash, prefix } = newBearer();
      const token = await inTransaction(workspaceId, userId, async (ctx) => {
        const made = await tokens.create(ctx, {
          name,
          hash,
          prefix,
          scopes,
          ...sessionAccess(request),
          expiresInDays: request.body.expiresInDays ?? null,
        });
        await activity.record(ctx, { actorId: userId, action: "tokens.create", entity: "api_token", entityId: made.id,
          before: null, after: made });
        return made;
      });
      reply.code(201);
      return { token, secret: bearer };
    },
  );

  // A new bearer for one of your own live tokens: a token with the same name and scopes (each still
  // held by your role) and the same lifetime replaces it, and the old one is revoked at once.
  api.post(
    "/api/w/:ws/tokens/:tokenId/rotate",
    { schema: { params: TokenParams, response: { 201: TokenCreatedSchema } }, config: { permission: "tokens.use" } },
    async (request, reply) => {
      const { workspaceId, userId } = tenantOf(request);
      const { bearer, hash, prefix } = newBearer();
      const token = await inTransaction(workspaceId, userId, async (ctx) => {
        const old = await tokens.get(ctx, request.params.tokenId);
        if (!old || old.userId !== userId) throw new AppError("not_found", 404);
        if (old.revokedAt || (old.expiresAt && Date.parse(old.expiresAt) <= Date.now())) throw new AppError("invalid", 400);
        const lifetime = old.expiresAt ? Math.ceil((Date.parse(old.expiresAt) - Date.parse(old.createdAt)) / DAY_MS) : null;
        const made = await tokens.create(ctx, {
          name: old.name,
          hash,
          prefix,
          scopes: grantable(request.member!.role, old.scopes),
          ...sessionAccess(request),
          expiresInDays: lifetime === null ? null : Math.min(Math.max(lifetime, 1), 366),
        });
        const revoked = (await tokens.revoke(ctx, old.id))!;
        await activity.record(ctx, { actorId: userId, action: "tokens.rotate", entity: "api_token", entityId: made.id,
          before: revoked, after: made });
        return made;
      });
      reply.code(201);
      return { token, secret: bearer };
    },
  );

  api.delete(
    "/api/w/:ws/tokens/:tokenId",
    { schema: { params: TokenParams, response: { 200: ApiTokenSchema } }, config: { permission: "tokens.use" } },
    async (request) => {
      const { workspaceId, userId } = tenantOf(request);
      return inTransaction(workspaceId, userId, async (ctx) => {
        const before = await visibleToken(request, ctx, request.params.tokenId);
        if (before.revokedAt) return before;
        const after = (await tokens.revoke(ctx, before.id))!;
        await activity.record(ctx, { actorId: userId, action: "tokens.revoke", entity: "api_token", entityId: after.id,
          before, after });
        return after;
      });
    },
  );

  // The newest requests made with a token, from the access log.
  api.get(
    "/api/w/:ws/tokens/:tokenId/requests",
    {
      schema: { params: TokenParams, querystring: TokenRequestQuery, response: { 200: Type.Array(AccessEntrySchema) } },
      config: { permission: "tokens.use" },
    },
    async (request) => {
      const ctx = tenantOf(request);
      const token = await visibleToken(request, ctx, request.params.tokenId);
      return tokens.accessLog(ctx, { tokenId: token.id, limit: request.query.limit });
    },
  );

  // The workspace's access log (ADR 0009), newest first: who called what, and how.
  api.get(
    "/api/w/:ws/access-log",
    {
      schema: { querystring: AccessLogQuery, response: { 200: Type.Array(AccessEntrySchema) } },
      config: { permission: "access.read" },
    },
    async (request) => tokens.accessLog(tenantOf(request), request.query),
  );
}
