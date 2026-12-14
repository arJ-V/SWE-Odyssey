// The connection pool. Settings come from the PG* environment (PGHOST, PGUSER, PGPASSFILE, ...),
// the same identity `dockctl` and psql use.
import pg from "pg";
import { AppError } from "@workdock/shared";

export type Queryable = Pick<pg.Pool, "query">;

export const pool = new pg.Pool({ max: Number(process.env.WD_DB_POOL ?? 10), application_name: "workdock-api" });

export async function query<T = Record<string, unknown>>(db: Queryable, text: string, params: unknown[] = []): Promise<T[]> {
  const result = await db.query(text, params);
  return result.rows as T[];
}

/** Transactions that may no longer commit: a command run inside them failed. */
const doomed = new WeakSet<object>();

export function doom(db: Queryable | undefined): void {
  if (db && db !== pool) doomed.add(db);
}

export function isDoomed(db: Queryable | undefined): boolean {
  return Boolean(db && doomed.has(db));
}

export function undoom(db: Queryable | undefined): void {
  if (db) doomed.delete(db);
}

/** Runs `fn` in one transaction on its own connection. A transaction a failed command doomed is
 * rolled back even when `fn` returns: 409 rolled_back. */
export async function withTx<T>(fn: (client: pg.PoolClient) => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const value = await fn(client);
    if (doomed.has(client)) throw new AppError("rolled_back", 409);
    await client.query("COMMIT");
    return value;
  } catch (error) {
    await client.query("ROLLBACK").catch(() => undefined);
    throw error;
  } finally {
    doomed.delete(client);
    client.release();
  }
}
