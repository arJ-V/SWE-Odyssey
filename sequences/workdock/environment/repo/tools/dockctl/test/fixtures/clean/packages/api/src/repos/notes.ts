// owns: notes
import type { TenantCtx } from "../db/tenant.js";

export async function list(ctx: TenantCtx) {
  const result = await ctx.db.query("SELECT id, text FROM notes WHERE workspace_id = $1 ORDER BY id", [ctx.workspaceId]);
  return result.rows;
}
