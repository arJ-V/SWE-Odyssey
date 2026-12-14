// owns: projects, project_summaries
import type { Project } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface ProjectRow {
  id: string;
  key: string;
  name: string;
  status: "active" | "archived";
  open_task_count: number;
  archived_at: Date | null;
  archived_by: string | null;
}

const COLUMNS = "id, key, name, status, open_task_count, archived_at, archived_by";

function toProject(row: ProjectRow): Project {
  return {
    type: "project",
    id: row.id,
    key: row.key,
    name: row.name,
    status: row.status,
    openTaskCount: row.open_task_count,
    archivedAt: row.archived_at ? row.archived_at.toISOString() : null,
    archivedBy: row.archived_by,
  };
}

export async function list(ctx: TenantCtx, status: "active" | "archived" = "active"): Promise<Project[]> {
  const rows = await query<ProjectRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM project_summaries WHERE workspace_id = $1 AND status = $2 ORDER BY name`,
    [ctx.workspaceId, status],
  );
  return rows.map(toProject);
}

/** A project by id, or by key (the client's URLs use keys). */
export async function get(ctx: TenantCtx, idOrKey: string): Promise<Project | null> {
  const rows = await query<ProjectRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM project_summaries WHERE workspace_id = $1 AND (id::text = $2 OR key = $2)`,
    [ctx.workspaceId, idOrKey],
  );
  return rows[0] ? toProject(rows[0]) : null;
}

export async function rename(ctx: TenantCtx, id: string, name: string): Promise<Project> {
  await query(ctx.db, "UPDATE projects SET name = $3 WHERE workspace_id = $1 AND id = $2", [ctx.workspaceId, id, name]);
  return (await get(ctx, id))!;
}

export async function archive(ctx: TenantCtx, id: string): Promise<Project> {
  await query(
    ctx.db,
    `UPDATE projects SET status = 'archived', archived_at = now(), archived_by = $3
     WHERE workspace_id = $1 AND id = $2`,
    [ctx.workspaceId, id, ctx.userId],
  );
  return (await get(ctx, id))!;
}

export async function restore(ctx: TenantCtx, id: string): Promise<Project> {
  await query(
    ctx.db,
    `UPDATE projects SET status = 'active', archived_at = NULL, archived_by = NULL
     WHERE workspace_id = $1 AND id = $2`,
    [ctx.workspaceId, id],
  );
  return (await get(ctx, id))!;
}

/** A new, empty, active project. The key must be free in the workspace (projects.key is unique). */
export async function create(ctx: TenantCtx, key: string, name: string): Promise<Project> {
  const rows = await query<{ id: string }>(
    ctx.db,
    "INSERT INTO projects (workspace_id, key, name) VALUES ($1, $2, $3) RETURNING id",
    [ctx.workspaceId, key, name],
  );
  return (await get(ctx, rows[0].id))!;
}
