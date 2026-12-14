// owns: workspace_extensions
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

/** The extensions of `all` that are on in the workspace (a missing row means on). */
export async function enabledOf(ctx: TenantCtx, all: string[]): Promise<string[]> {
  const rows = await query<{ extension_id: string }>(
    ctx.db,
    "SELECT extension_id FROM workspace_extensions WHERE workspace_id = $1 AND NOT enabled",
    [ctx.workspaceId],
  );
  const off = new Set(rows.map((row) => row.extension_id));
  return all.filter((id) => !off.has(id));
}
