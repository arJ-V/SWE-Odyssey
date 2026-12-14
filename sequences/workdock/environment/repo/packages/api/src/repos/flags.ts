// owns: workspace_flags
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

/** Whether a workspace switch is on; a switch never set is off. */
export async function isOn(ctx: TenantCtx, flag: string): Promise<boolean> {
  const rows = await query<{ on: boolean }>(
    ctx.db,
    `SELECT "on" FROM workspace_flags WHERE workspace_id = $1 AND flag = $2`,
    [ctx.workspaceId, flag],
  );
  return rows[0]?.on ?? false;
}
