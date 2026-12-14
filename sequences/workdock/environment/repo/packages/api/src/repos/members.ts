// owns: memberships, member_profiles
import type { Membership, Role } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface MemberRow {
  id: string;
  user_id: string;
  email: string;
  display_name: string;
  role: Role;
}

const COLUMNS = "id, user_id, email, display_name, role::text AS role";

function toMembership(row: MemberRow): Membership {
  return {
    type: "membership",
    id: row.id,
    userId: row.user_id,
    email: row.email,
    displayName: row.display_name,
    role: row.role,
  };
}

export async function list(ctx: TenantCtx): Promise<Membership[]> {
  const rows = await query<MemberRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM member_profiles WHERE workspace_id = $1 ORDER BY display_name`,
    [ctx.workspaceId],
  );
  return rows.map(toMembership);
}

export async function get(ctx: TenantCtx, userId: string): Promise<Membership | null> {
  const rows = await query<MemberRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM member_profiles WHERE workspace_id = $1 AND user_id = $2`,
    [ctx.workspaceId, userId],
  );
  return rows[0] ? toMembership(rows[0]) : null;
}

export async function setRole(ctx: TenantCtx, userId: string, role: Role): Promise<Membership | null> {
  await query(ctx.db, "UPDATE memberships SET role = $3::member_role WHERE workspace_id = $1 AND user_id = $2", [
    ctx.workspaceId,
    userId,
    role,
  ]);
  return get(ctx, userId);
}
