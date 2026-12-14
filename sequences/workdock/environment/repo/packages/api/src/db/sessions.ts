// Sessions and the people directory.
import { createHash, randomBytes } from "node:crypto";
import type { Role } from "@workdock/shared";
import { pool, query } from "./pool.js";

const SESSION_HOURS = 12;

export interface WorkspaceAccess {
  role: Role;
  /** Extensions switched off in the workspace. */
  disabled: string[];
}

export type SessionContext = Record<string, WorkspaceAccess>;

export interface Session {
  userId: string;
  email: string;
  displayName: string;
  context: SessionContext;
}

export interface DirectoryUser {
  id: string;
  email: string;
  displayName: string;
}

function hash(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

export async function userByEmail(email: string): Promise<DirectoryUser | null> {
  const rows = await query<{ id: string; email: string; display_name: string }>(
    pool,
    "SELECT id, email, display_name FROM directory.users WHERE lower(email) = lower($1)",
    [email.trim()],
  );
  return rows[0] ? { id: rows[0].id, email: rows[0].email, displayName: rows[0].display_name } : null;
}

/** The person's memberships: workspace id and role. */
export async function membershipsOf(userId: string): Promise<{ workspaceId: string; role: Role }[]> {
  const rows = await query<{ workspace_id: string; role: Role }>(
    pool,
    "SELECT workspace_id, role::text AS role FROM memberships WHERE user_id = $1",
    [userId],
  );
  return rows.map((row) => ({ workspaceId: row.workspace_id, role: row.role }));
}

export async function createSession(userId: string): Promise<string> {
  const token = randomBytes(32).toString("base64url");
  await query(
    pool,
    `INSERT INTO sessions (token_hash, user_id, expires_at)
     VALUES ($1, $2, now() + make_interval(hours => $3))`,
    [hash(token), userId, SESSION_HOURS],
  );
  return token;
}

export async function loadSession(token: string): Promise<Session | null> {
  const rows = await query<{ user_id: string; email: string; display_name: string; context: SessionContext }>(
    pool,
    `SELECT s.user_id, u.email, u.display_name, s.context
     FROM sessions s JOIN directory.users u ON u.id = s.user_id
     WHERE s.token_hash = $1 AND s.expires_at > now()`,
    [hash(token)],
  );
  const row = rows[0];
  return row ? { userId: row.user_id, email: row.email, displayName: row.display_name, context: row.context } : null;
}

export async function deleteSession(token: string): Promise<void> {
  await query(pool, "DELETE FROM sessions WHERE token_hash = $1", [hash(token)]);
}
