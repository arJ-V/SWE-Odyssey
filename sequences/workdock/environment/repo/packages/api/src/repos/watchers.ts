// owns: project_watchers
// Who watches which project (docs/adr/0012-notifications.md). Watching is a person's own state: it
// is not in the activity log, and nobody else sees whom a project's watchers are, only how many.
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

/** Starts watching; returns false when the person already watched the project. */
export async function watch(ctx: TenantCtx, projectId: string, userId: string): Promise<boolean> {
  const rows = await query<{ project_id: string }>(
    ctx.db,
    `INSERT INTO project_watchers (workspace_id, project_id, user_id) VALUES ($1, $2, $3)
     ON CONFLICT (project_id, user_id) DO NOTHING
     RETURNING project_id`,
    [ctx.workspaceId, projectId, userId],
  );
  return rows.length > 0;
}

/** Stops watching; returns false when the person did not watch the project. */
export async function unwatch(ctx: TenantCtx, projectId: string, userId: string): Promise<boolean> {
  const rows = await query<{ project_id: string }>(
    ctx.db,
    "DELETE FROM project_watchers WHERE workspace_id = $1 AND project_id = $2 AND user_id = $3 RETURNING project_id",
    [ctx.workspaceId, projectId, userId],
  );
  return rows.length > 0;
}

/** Whether a person watches a project, and how many people do. */
export async function state(ctx: TenantCtx, projectId: string, userId: string): Promise<{ watching: boolean; watchers: number }> {
  const rows = await query<{ watching: boolean; watchers: number }>(
    ctx.db,
    `SELECT bool_or(user_id = $3) IS TRUE AS watching, count(*)::int AS watchers
     FROM project_watchers WHERE workspace_id = $1 AND project_id = $2`,
    [ctx.workspaceId, projectId, userId],
  );
  return { watching: rows[0]?.watching ?? false, watchers: rows[0]?.watchers ?? 0 };
}

/** The people who watch a project, in the order they started. */
export async function watchersOf(ctx: TenantCtx, projectId: string): Promise<string[]> {
  const rows = await query<{ user_id: string }>(
    ctx.db,
    "SELECT user_id FROM project_watchers WHERE workspace_id = $1 AND project_id = $2 ORDER BY created_at, user_id",
    [ctx.workspaceId, projectId],
  );
  return rows.map((row) => row.user_id);
}

/** The projects a person watches, with how many people watch each, most recently watched first. */
export async function watchedBy(ctx: TenantCtx, userId: string): Promise<{ projectId: string; watchers: number }[]> {
  const rows = await query<{ project_id: string; watchers: number }>(
    ctx.db,
    `SELECT w.project_id, (SELECT count(*) FROM project_watchers o WHERE o.project_id = w.project_id)::int AS watchers
     FROM project_watchers w
     WHERE w.workspace_id = $1 AND w.user_id = $2
     ORDER BY w.created_at DESC, w.project_id`,
    [ctx.workspaceId, userId],
  );
  return rows.map((row) => ({ projectId: row.project_id, watchers: row.watchers }));
}
