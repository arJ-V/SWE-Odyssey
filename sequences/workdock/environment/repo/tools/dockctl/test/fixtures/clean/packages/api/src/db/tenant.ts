export interface TenantCtx {
  workspaceId: string;
  userId: string;
  db: { query: (text: string, params?: unknown[]) => Promise<{ rows: unknown[] }> };
}
