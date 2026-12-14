// owns: macros
import type { Macro, MacroStepT } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface MacroRow {
  id: string;
  name: string;
  user_id: string;
  shared: boolean;
  steps: MacroStepT[];
}

function toMacro(row: MacroRow): Macro {
  return { type: "macro", id: row.id, name: row.name, userId: row.user_id, shared: row.shared, steps: row.steps };
}

/** The member's own macros and the ones shared in the workspace. */
export async function list(ctx: TenantCtx): Promise<Macro[]> {
  const rows = await query<MacroRow>(
    ctx.db,
    `SELECT id, name, user_id, shared, steps FROM macros
     WHERE workspace_id = $1 AND (user_id = $2 OR shared) ORDER BY name, id`,
    [ctx.workspaceId, ctx.userId],
  );
  return rows.map(toMacro);
}

export async function get(ctx: TenantCtx, id: string): Promise<Macro | null> {
  const rows = await query<MacroRow>(
    ctx.db,
    `SELECT id, name, user_id, shared, steps FROM macros
     WHERE workspace_id = $1 AND id = $2 AND (user_id = $3 OR shared)`,
    [ctx.workspaceId, id, ctx.userId],
  );
  return rows[0] ? toMacro(rows[0]) : null;
}

export async function save(ctx: TenantCtx, name: string, steps: MacroStepT[]): Promise<Macro> {
  const rows = await query<MacroRow>(
    ctx.db,
    `INSERT INTO macros (workspace_id, user_id, name, steps) VALUES ($1, $2, $3, $4)
     RETURNING id, name, user_id, shared, steps`,
    [ctx.workspaceId, ctx.userId, name, JSON.stringify(steps)],
  );
  return toMacro(rows[0]);
}

/** Shares or unshares one of the member's own macros. */
export async function share(ctx: TenantCtx, id: string, shared: boolean): Promise<Macro | null> {
  const rows = await query<MacroRow>(
    ctx.db,
    `UPDATE macros SET shared = $4 WHERE workspace_id = $1 AND id = $2 AND user_id = $3
     RETURNING id, name, user_id, shared, steps`,
    [ctx.workspaceId, id, ctx.userId, shared],
  );
  return rows[0] ? toMacro(rows[0]) : null;
}

export async function remove(ctx: TenantCtx, id: string): Promise<boolean> {
  const rows = await query(ctx.db, "DELETE FROM macros WHERE workspace_id = $1 AND id = $2 AND user_id = $3 RETURNING id", [
    ctx.workspaceId,
    id,
    ctx.userId,
  ]);
  return rows.length > 0;
}
