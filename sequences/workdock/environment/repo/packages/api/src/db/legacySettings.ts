// Storage of the settings page (/settings): one row per workspace and key, values as text.
import { pool, query } from "./pool.js";

export async function readSettings(slug: string): Promise<Record<string, string>> {
  const rows = await query<{ key: string; value: string }>(
    pool,
    "SELECT key, value FROM legacy_settings WHERE workspace_slug = $1 ORDER BY key",
    [slug],
  );
  return Object.fromEntries(rows.map((row) => [row.key, row.value]));
}

export async function writeSettings(slug: string, values: Record<string, string>): Promise<void> {
  for (const [key, value] of Object.entries(values)) {
    await query(
      pool,
      `INSERT INTO legacy_settings (workspace_slug, key, value) VALUES ($1, $2, $3)
       ON CONFLICT (workspace_slug, key) DO UPDATE SET value = excluded.value, updated_at = now()`,
      [slug, key, value],
    );
  }
}
