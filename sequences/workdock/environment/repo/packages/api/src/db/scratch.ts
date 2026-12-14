// A scratch database for the API's unit tests (`pnpm test:unit`; docs/runbooks/testing.md). Each test
// file makes its own, named after it, so files run in parallel without meeting: a fresh copy of the
// environment's empty database (template `workdock_empty`, what `deploy --rehearse --empty` starts
// from: the people directory and nothing else), brought to this tree with `dockctl deploy
// --component db --component seed`, as any new database is. It is dropped when the file is done
// (WD_TEST_KEEP=1 keeps it, to look at with `PGDATABASE=workdock_test_<name> psql`).
//
// Your own database is never touched: the PG* settings are used for the server and the identity,
// never for the database name. Fixtures are written here, as the builder, the way the app's own
// rows look; the code under test reads and writes them through the repositories and TenantCtx.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import pg from "pg";
import type { Role } from "@workdock/shared";
import { query } from "./pool.js";
import { tenant, type TenantCtx } from "./tenant.js";

const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));
const TEMPLATE = "workdock_empty";

export interface Person {
  id: string;
  email: string;
  name: string;
}

export interface Scratch {
  /** The database's name. */
  name: string;
  pool: pg.Pool;
  /** A TenantCtx on the scratch database. */
  ctx(workspaceId: string, userId?: string): TenantCtx;
  /** `n` people of the directory, always the same ones for the same n (ordered by email). */
  people(n: number): Promise<Person[]>;
  workspace(slug: string, name?: string): Promise<{ id: string; slug: string }>;
  member(workspaceId: string, person: Person, role: Role): Promise<void>;
  project(workspaceId: string, key: string, name?: string, status?: "active" | "archived"): Promise<{ id: string; key: string }>;
  task(workspaceId: string, projectId: string, title: string, options?: { assigneeId?: string; done?: boolean }): Promise<{ id: string }>;
  sql<T = Record<string, unknown>>(text: string, params?: unknown[]): Promise<T[]>;
  /** Runs `fn` with a TenantCtx whose queries share one transaction, committed when it returns and
   * rolled back when it throws (like tenant.ts's inTransaction, on the scratch database). */
  transaction<T>(workspaceId: string, userId: string, fn: (ctx: TenantCtx) => Promise<T>): Promise<T>;
  close(): Promise<void>;
}

async function onMaintenance(statement: string): Promise<void> {
  const client = new pg.Client({ database: "postgres", application_name: "workdock-test" });
  await client.connect();
  try {
    await client.query(statement);
  } finally {
    await client.end();
  }
}

function deploy(database: string): void {
  const done = spawnSync(
    process.execPath,
    [`${ROOT}tools/dockctl/main.mjs`, "deploy", "--component", "db", "--component", "seed"],
    { cwd: ROOT, encoding: "utf8", env: { ...process.env, PGDATABASE: database } },
  );
  if (done.status !== 0) throw new Error(`scratch database ${database}: deploy failed\n${done.stdout}\n${done.stderr}`);
}

/** Makes `workdock_test_<tag>` afresh and brings it to this tree's migrations and reference data. */
export async function scratchDatabase(tag: string): Promise<Scratch> {
  if (!/^[a-z0-9_]{1,40}$/.test(tag)) throw new Error(`scratch database tag ${tag}: lower case, digits and _ only`);
  const name = `workdock_test_${tag}`;
  await onMaintenance(`DROP DATABASE IF EXISTS ${name} WITH (FORCE)`);
  await onMaintenance(`CREATE DATABASE ${name} TEMPLATE ${TEMPLATE} STRATEGY FILE_COPY`);
  deploy(name);
  const pool = new pg.Pool({ database: name, max: 4, application_name: "workdock-test" });
  const sql = <T = Record<string, unknown>>(text: string, params: unknown[] = []) => query<T>(pool, text, params);

  return {
    name,
    pool,
    sql,
    ctx: (workspaceId, userId = "") => tenant(workspaceId, userId, pool),
    async people(n) {
      const rows = await sql<Person>("SELECT id, email, display_name AS name FROM directory.users ORDER BY email LIMIT $1", [n]);
      if (rows.length < n) throw new Error(`the directory of ${name} has ${rows.length} people; the test wants ${n}`);
      return rows;
    },
    async workspace(slug, wsName) {
      const [row] = await sql<{ id: string }>("INSERT INTO workspaces (slug, name) VALUES ($1, $2) RETURNING id", [
        slug,
        wsName ?? slug,
      ]);
      return { id: row.id, slug };
    },
    async member(workspaceId, person, role) {
      await sql("INSERT INTO memberships (workspace_id, user_id, role) VALUES ($1, $2, $3::member_role)", [
        workspaceId,
        person.id,
        role,
      ]);
    },
    async project(workspaceId, key, projectName, status = "active") {
      const [row] = await sql<{ id: string }>(
        `INSERT INTO projects (workspace_id, key, name, status, archived_at)
         VALUES ($1, $2, $3, $4, CASE WHEN $4 = 'archived' THEN now() END) RETURNING id`,
        [workspaceId, key, projectName ?? key, status],
      );
      return { id: row.id, key };
    },
    async task(workspaceId, projectId, title, options = {}) {
      const [row] = await sql<{ id: string }>(
        `INSERT INTO tasks (workspace_id, project_id, title, state, assignee_id, completed_at, created_at)
         VALUES ($1, $2, $3, $4, $5, CASE WHEN $4 = 'done' THEN now() END, clock_timestamp()) RETURNING id`,
        [workspaceId, projectId, title, options.done ? "done" : "open", options.assigneeId ?? null],
      );
      return { id: row.id };
    },
    async transaction(workspaceId, userId, fn) {
      const client = await pool.connect();
      try {
        await client.query("BEGIN");
        const value = await fn(tenant(workspaceId, userId, client));
        await client.query("COMMIT");
        return value;
      } catch (error) {
        await client.query("ROLLBACK").catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
    async close() {
      await pool.end();
      if (process.env.WD_TEST_KEEP !== "1") await onMaintenance(`DROP DATABASE IF EXISTS ${name} WITH (FORCE)`);
    },
  };
}
