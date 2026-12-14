// Workspace roles, highest rank first. A person has exactly one role per workspace
// (memberships.role, the enum member_role in db/migrations/0001_workspaces.sql).
export const ROLES = ["owner", "admin", "member", "guest"] as const;

export type Role = (typeof ROLES)[number];

export function isRole(value: unknown): value is Role {
  return typeof value === "string" && (ROLES as readonly string[]).includes(value);
}

/** Higher is more senior: owner 4, admin 3, member 2, guest 1; 0 for anything else. */
export function rank(role: string | null | undefined): number {
  const index = (ROLES as readonly string[]).indexOf(role ?? "");
  return index < 0 ? 0 : ROLES.length - index;
}
