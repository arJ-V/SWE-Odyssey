export const PERMISSIONS = {
  "notes.read": ["owner", "admin", "member", "guest"],
  "notes.write": ["owner", "admin", "member"],
} as const;

export const PUBLIC_ROUTES = ["GET /api/health"] as const;
