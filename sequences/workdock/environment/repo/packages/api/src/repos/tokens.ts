// owns: api_tokens, access_log, directory.users
// API tokens and the access log (docs/adr/0009-api-tokens.md). The token hook
// (src/tokens/auth.ts) authenticates bearers and writes the access log through this file; the
// Tokens page reads and writes tokens through src/routes/tokens.ts.
import type { AccessEntry, AccessLogFilter, ApiToken, Role } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface TokenRow {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  user_id: string;
  owner_name: string;
  created_at: Date;
  expires_at: Date | null;
  last_used_at: Date | null;
  revoked_at: Date | null;
}

const COLUMNS = `t.id, t.name, t.prefix, t.scopes, t.user_id, u.display_name AS owner_name, t.created_at, t.expires_at,
  t.last_used_at, t.revoked_at`;
const FROM = "api_tokens t JOIN directory.users u ON u.id = t.user_id";

function iso(value: Date | null): string | null {
  return value ? value.toISOString() : null;
}

function toToken(row: TokenRow): ApiToken {
  return {
    type: "api_token",
    id: row.id,
    name: row.name,
    prefix: row.prefix,
    scopes: row.scopes,
    userId: row.user_id,
    ownerName: row.owner_name,
    createdAt: row.created_at.toISOString(),
    expiresAt: iso(row.expires_at),
    lastUsedAt: iso(row.last_used_at),
    revokedAt: iso(row.revoked_at),
  };
}

/** A live token found by its bearer's hash, with what a request made with it acts as. */
export interface AuthenticatedToken {
  id: string;
  prefix: string;
  scopes: string[];
  userId: string;
  email: string;
  displayName: string;
  role: Role;
  disabled: string[];
}

/**
 * The token of the context's workspace whose bearer hashes to `hash`, if it is neither revoked nor
 * expired. The context names the workspace only: nobody is known yet.
 */
export async function authenticate(ctx: TenantCtx, hash: string): Promise<AuthenticatedToken | null> {
  const rows = await query<{
    id: string; prefix: string; scopes: string[]; user_id: string; email: string; display_name: string; role: Role;
    disabled: string[];
  }>(
    ctx.db,
    `SELECT t.id, t.prefix, t.scopes, t.user_id, u.email, u.display_name, t.role::text AS role, t.disabled
     FROM api_tokens t JOIN directory.users u ON u.id = t.user_id
     WHERE t.workspace_id = $1 AND t.token_hash = $2 AND t.revoked_at IS NULL
       AND (t.expires_at IS NULL OR t.expires_at > now())`,
    [ctx.workspaceId, hash],
  );
  const row = rows[0];
  if (!row) return null;
  return {
    id: row.id,
    prefix: row.prefix,
    scopes: row.scopes,
    userId: row.user_id,
    email: row.email,
    displayName: row.display_name,
    role: row.role,
    disabled: row.disabled,
  };
}

/** Tokens of the workspace, newest first: one person's (`userId`) or everyone's (null). Revoked and
 * expired ones only when `inactive` is set. */
export async function list(ctx: TenantCtx, filter: { userId: string | null; inactive: boolean }): Promise<ApiToken[]> {
  const rows = await query<TokenRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM ${FROM}
     WHERE t.workspace_id = $1 AND ($2::uuid IS NULL OR t.user_id = $2::uuid)
       AND ($3 OR (t.revoked_at IS NULL AND (t.expires_at IS NULL OR t.expires_at > now())))
     ORDER BY t.created_at DESC, t.id`,
    [ctx.workspaceId, filter.userId, filter.inactive],
  );
  return rows.map(toToken);
}

export async function get(ctx: TenantCtx, id: string): Promise<ApiToken | null> {
  const rows = await query<TokenRow>(ctx.db, `SELECT ${COLUMNS} FROM ${FROM} WHERE t.workspace_id = $1 AND t.id = $2`, [
    ctx.workspaceId,
    id,
  ]);
  return rows[0] ? toToken(rows[0]) : null;
}

export interface NewToken {
  name: string;
  hash: string;
  prefix: string;
  scopes: string[];
  role: Role;
  disabled: string[];
  expiresInDays: number | null;
}

/** Makes a token for the context's person. */
export async function create(ctx: TenantCtx, input: NewToken): Promise<ApiToken> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `INSERT INTO api_tokens (workspace_id, user_id, name, token_hash, prefix, scopes, role, disabled, expires_at)
     VALUES ($1, $2, $3, $4, $5, $6::text[], $7::member_role, $8::text[],
             CASE WHEN $9::integer IS NULL THEN NULL ELSE now() + make_interval(days => $9::integer) END)
     RETURNING id`,
    [ctx.workspaceId, ctx.userId, input.name, input.hash, input.prefix, input.scopes, input.role, input.disabled, input.expiresInDays],
  );
  return (await get(ctx, rows[0].id))!;
}

/** Revokes a token, recording the context's person as the one who did; a revoked token stays as it
 * was revoked. Null when the workspace has no such token. */
export async function revoke(ctx: TenantCtx, id: string): Promise<ApiToken | null> {
  await query(
    ctx.db,
    `UPDATE api_tokens SET revoked_at = now(), revoked_by = $3
     WHERE workspace_id = $1 AND id = $2 AND revoked_at IS NULL`,
    [ctx.workspaceId, id, ctx.userId],
  );
  return get(ctx, id);
}

/** Notes that a token was used, at most once a minute per token. */
export async function touch(ctx: TenantCtx, id: string): Promise<void> {
  await query(
    ctx.db,
    `UPDATE api_tokens SET last_used_at = now()
     WHERE workspace_id = $1 AND id = $2 AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')`,
    [ctx.workspaceId, id],
  );
}

export interface AccessLine {
  auth: "session" | "token";
  tokenId: string | null;
  method: string;
  route: string;
  path: string;
  status: number;
  userAgent: string | null;
}

/** One line of the access log, for the context's workspace and person. */
export async function logAccess(ctx: TenantCtx, entry: AccessLine): Promise<void> {
  await query(
    ctx.db,
    `INSERT INTO access_log (workspace_id, user_id, auth, token_id, method, route, path, status, user_agent)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)`,
    [ctx.workspaceId, ctx.userId, entry.auth, entry.tokenId, entry.method, entry.route, entry.path, entry.status,
      entry.userAgent],
  );
}

const DEFAULT_ENTRIES = 50;

interface AccessRow {
  id: string;
  at: Date;
  user_id: string;
  user_name: string;
  auth: "session" | "token";
  token_id: string | null;
  token_name: string | null;
  token_prefix: string | null;
  method: string;
  route: string;
  path: string;
  status: number;
  user_agent: string | null;
}

/** The workspace's access log, newest first. */
export async function accessLog(ctx: TenantCtx, filter: AccessLogFilter = {}): Promise<AccessEntry[]> {
  const conditions = ["a.workspace_id = $1"];
  const params: unknown[] = [ctx.workspaceId];
  const add = (sql: string, value: unknown) => {
    params.push(value);
    conditions.push(sql.replace("?", "$" + params.length));
  };
  if (filter.since) add("a.at >= ?::timestamptz", filter.since);
  if (filter.before) add("a.id < ?::bigint", filter.before);
  if (filter.auth) add("a.auth = ?", filter.auth);
  if (filter.userId) add("a.user_id = ?::uuid", filter.userId);
  if (filter.tokenId) add("a.token_id = ?::uuid", filter.tokenId);
  params.push(filter.limit ?? DEFAULT_ENTRIES);
  const rows = await query<AccessRow>(
    ctx.db,
    `SELECT a.id::text AS id, a.at, a.user_id, u.display_name AS user_name, a.auth, a.token_id, t.name AS token_name,
            t.prefix AS token_prefix, a.method, a.route, a.path, a.status, a.user_agent
     FROM access_log a
     JOIN directory.users u ON u.id = a.user_id
     LEFT JOIN api_tokens t ON t.id = a.token_id
     WHERE ${conditions.join(" AND ")}
     ORDER BY a.at DESC, a.id DESC
     LIMIT $${params.length}`,
    params,
  );
  return rows.map((row) => ({
    type: "access_entry" as const,
    id: row.id,
    at: row.at.toISOString(),
    userId: row.user_id,
    userName: row.user_name,
    auth: row.auth,
    tokenId: row.token_id,
    tokenName: row.token_name,
    tokenPrefix: row.token_prefix,
    method: row.method,
    route: row.route,
    path: row.path,
    status: row.status,
    userAgent: row.user_agent,
  }));
}
