// owns: labels, task_labels, label_colors
import type { Label } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface LabelRow {
  id: string;
  name: string;
  color: string;
}

function toLabel(row: LabelRow): Label {
  return { type: "label", id: row.id, name: row.name, color: row.color };
}

export async function list(ctx: TenantCtx): Promise<Label[]> {
  const rows = await query<LabelRow>(
    ctx.db,
    "SELECT id, name, color FROM labels WHERE workspace_id = $1 ORDER BY name",
    [ctx.workspaceId],
  );
  return rows.map(toLabel);
}

export async function get(ctx: TenantCtx, id: string): Promise<Label | null> {
  const rows = await query<LabelRow>(
    ctx.db,
    "SELECT id, name, color FROM labels WHERE workspace_id = $1 AND id = $2",
    [ctx.workspaceId, id],
  );
  return rows[0] ? toLabel(rows[0]) : null;
}

/** A new label; without a colour it gets the next one of the house colours (label_colors), in turn. */
export async function create(ctx: TenantCtx, name: string, color?: string | null): Promise<Label> {
  const rows = await query<LabelRow>(
    ctx.db,
    `INSERT INTO labels (workspace_id, name, color)
     VALUES ($1, $2, coalesce($3, (
         SELECT c.hex FROM label_colors c
         ORDER BY c.position
         OFFSET (SELECT count(*) FROM labels l WHERE l.workspace_id = $1) % greatest((SELECT count(*) FROM label_colors), 1)
         LIMIT 1), '#8892a0'))
     RETURNING id, name, color`,
    [ctx.workspaceId, name, color ?? null],
  );
  return toLabel(rows[0]);
}

export async function remove(ctx: TenantCtx, id: string): Promise<boolean> {
  const rows = await query(ctx.db, "DELETE FROM labels WHERE workspace_id = $1 AND id = $2 RETURNING id", [
    ctx.workspaceId,
    id,
  ]);
  return rows.length > 0;
}

/** Attaches a label of this workspace to a task; the caller has checked that the task is here. */
export async function attach(ctx: TenantCtx, taskId: string, labelId: string): Promise<void> {
  await query(
    ctx.db,
    `INSERT INTO task_labels (task_id, label_id)
     SELECT $2, id FROM labels WHERE workspace_id = $1 AND id = $3
     ON CONFLICT DO NOTHING`,
    [ctx.workspaceId, taskId, labelId],
  );
}

export async function detach(ctx: TenantCtx, taskId: string, labelId: string): Promise<void> {
  await query(
    ctx.db,
    `DELETE FROM task_labels WHERE task_id = $2
       AND label_id IN (SELECT id FROM labels WHERE workspace_id = $1 AND id = $3)`,
    [ctx.workspaceId, taskId, labelId],
  );
}

export async function purge(ctx: TenantCtx): Promise<number> {
  const rows = await query(ctx.db, "DELETE FROM labels WHERE workspace_id = $1 RETURNING id", [ctx.workspaceId]);
  return rows.length;
}
