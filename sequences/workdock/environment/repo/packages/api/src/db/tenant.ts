// Tenancy (convention C6, ADR 0005). Every repository function takes a TenantCtx first and filters
// by its workspace; `:ws` is resolved against the caller's memberships by the session hook.
import type { Workspace } from "@workdock/shared";
import { doom, isDoomed, pool, query, undoom, withTx, type Queryable } from "./pool.js";

export { doom };

export interface TenantCtx {
  workspaceId: string;
  userId: string;
  db: Queryable;
}

export function tenant(workspaceId: string, userId: string, db: Queryable = pool): TenantCtx {
  return { workspaceId, userId, db };
}

/** Runs `fn` with a TenantCtx whose queries share one transaction. */
export function inTransaction<T>(workspaceId: string, userId: string, fn: (ctx: TenantCtx) => Promise<T>): Promise<T> {
  return withTx((client) => fn(tenant(workspaceId, userId, client)));
}

export async function workspaceBySlug(slug: string): Promise<Workspace | null> {
  const rows = await query<{ id: string; slug: string; name: string }>(
    pool,
    "SELECT id, slug, name FROM workspace_directory WHERE slug = $1",
    [slug],
  );
  return rows[0] ? { type: "workspace", ...rows[0] } : null;
}

export async function workspacesByIds(ids: string[]): Promise<Workspace[]> {
  const rows = await query<{ id: string; slug: string; name: string }>(
    pool,
    "SELECT id, slug, name FROM workspace_directory WHERE id = ANY($1::uuid[]) ORDER BY name",
    [ids],
  );
  return rows.map((row) => ({ type: "workspace" as const, ...row }));
}

/** Runs `fn` in a savepoint of the transaction `db`: when it throws, only its own work is undone,
 * and the transaction stays usable (that failure does not doom it). */
export async function inSavepoint<T>(
  db: Queryable,
  name: string,
  fn: () => Promise<T>,
): Promise<{ ok: true; value: T } | { ok: false; error: unknown }> {
  const wasDoomed = isDoomed(db);
  await db.query(`SAVEPOINT ${name}`);
  try {
    const value = await fn();
    await db.query(`RELEASE SAVEPOINT ${name}`);
    return { ok: true, value };
  } catch (error) {
    await db.query(`ROLLBACK TO SAVEPOINT ${name}`);
    if (!wasDoomed) undoom(db);
    return { ok: false, error };
  }
}
