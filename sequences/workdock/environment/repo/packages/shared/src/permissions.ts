// The permission map: which roles hold each permission. `can()` is the only question anyone asks:
// the API guard asks it for a route's `config.permission`, the palette for a command's manifest
// permission (docs/adr/0003-one-permission-map.md).
import type { Role } from "./roles.js";

export const PERMISSIONS = {
  "workspace.read": ["owner", "admin", "member", "guest"],
  "workspace.export": ["owner", "admin"],
  "projects.read": ["owner", "admin", "member", "guest"],
  "projects.rename": ["owner", "admin", "member"],
  "projects.archive": ["owner", "admin"],
  "tasks.write": ["owner", "admin", "member"],
  "tasks.export": ["owner", "admin", "member"],
  "labels.manage": ["owner", "admin", "member"],
  "labels.purge": ["owner", "admin"],
  "tokens.use": ["owner", "admin", "member", "guest"],
  "tokens.manage": ["owner", "admin"],
  "access.read": ["owner", "admin"],
  "comments.write": ["owner", "admin", "member", "guest"],
  "comments.moderate": ["owner", "admin"],
  "templates.manage": ["owner", "admin", "member"],
  "projects.create": ["owner", "admin", "member"],
  "members.read": ["owner", "admin", "member", "guest"],
  "members.manage": ["owner", "admin"],
  "macros.use": ["owner", "admin", "member", "guest"],
  "settings.manage": ["owner", "admin"],
  "activity.read": ["owner", "admin", "member"],
} as const satisfies Record<string, readonly Role[]>;

export type Permission = keyof typeof PERMISSIONS;

/** Routes anyone may call without a permission (they check the session themselves where needed). */
export const PUBLIC_ROUTES = ["GET /api/health", "POST /api/session", "DELETE /api/session", "GET /api/me"] as const;

export function isPermission(value: string): value is Permission {
  return Object.prototype.hasOwnProperty.call(PERMISSIONS, value);
}

export function can(role: Role | string | null | undefined, permission: string): boolean {
  if (!role || !isPermission(permission)) return false;
  return (PERMISSIONS[permission] as readonly string[]).includes(role);
}
