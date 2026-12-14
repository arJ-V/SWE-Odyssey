// The database: migrations (convention C1), the seed, and psql, all as the identity in PG*.
//
//   db migrate [--dir DIR]   apply pending migrations: files NNNN_<name>.sql in order, each once,
//                            each file in one transaction, refusing an applied file whose
//                            checksum changed
//   db status                applied and pending migrations
//   db psql                  an interactive psql
//
// `dockctl dev seed`: the development fixture (db/dev/*.sql), a sandbox workspace for working on the
// app locally; never part of a deploy.
//
// and `dockctl ext list|enable|disable <slug> [<id>] [--ticket T] [--note TEXT]`: extension switches
// per workspace, for ops. The switches live in workspace_extensions; a missing row means on. Every
// change is written to ops_audit with who made it and the ticket (`dockctl activity --ops`).
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { userInfo } from "node:os";
import { basename, join, resolve } from "node:path";
import { readManifests } from "./lib/manifests.mjs";
import { exec } from "./run.mjs";

const NAME = /^\d{4}_[a-z0-9_]+\.sql$/;
const PSQL = ["-X", "-q", "-v", "ON_ERROR_STOP=1"];

function psqlRows(sql) {
  const done = spawnSync("psql", [...PSQL, "-A", "-t", "-F", "\t", "-c", sql], { encoding: "utf8" });
  if (done.error) throw new Error(`psql: ${done.error.message}`);
  if (done.status !== 0) throw new Error(`psql: ${done.stderr.trim()}`);
  return done.stdout.split("\n").filter(Boolean).map((line) => line.split("\t"));
}

function ensureTable() {
  psqlRows(`CREATE TABLE IF NOT EXISTS schema_migrations (
      name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())`);
}

function migrationFiles(dir) {
  if (!existsSync(dir)) throw new Error(`no migrations directory ${dir}`);
  const files = readdirSync(dir).filter((f) => f.endsWith(".sql")).sort();
  const bad = files.filter((f) => !NAME.test(f));
  if (bad.length) throw new Error(`migration file names must be NNNN_<name>.sql: ${bad.join(", ")}`);
  return files.map((name) => {
    const path = join(dir, name);
    return { name, path, checksum: createHash("sha256").update(readFileSync(path)).digest("hex") };
  });
}

function applied() {
  ensureTable();
  return new Map(psqlRows("SELECT name, checksum FROM schema_migrations ORDER BY name"));
}

export function migrate(dir) {
  const done = applied();
  let count = 0;
  for (const file of migrationFiles(dir)) {
    const recorded = done.get(file.name);
    if (recorded !== undefined) {
      if (recorded !== file.checksum) {
        throw new Error(`${file.name} was applied with checksum ${recorded.slice(0, 12)}; the file now has ` +
          `${file.checksum.slice(0, 12)} (applied migrations are never edited)`);
      }
      continue;
    }
    exec("psql", [...PSQL, "-1", "-f", file.path, "-c",
      `INSERT INTO schema_migrations (name, checksum) VALUES ('${file.name}', '${file.checksum}')`]);
    console.log(`db: applied ${file.name}`);
    count++;
  }
  console.log(`db: ${count} migration(s) applied, ${done.size + count} in total`);
}

function runFiles(dir, verb) {
  if (!existsSync(dir)) throw new Error(`no directory ${dir}`);
  for (const name of readdirSync(dir).filter((f) => f.endsWith(".sql")).sort()) {
    exec("psql", [...PSQL, "-1", "-f", join(dir, name)]);
    console.log(`db: ${verb} ${basename(name)}`);
  }
}

export function seed(root) {
  runFiles(join(root, "db/seed"), "seeded");
}

/** `dockctl dev seed`: the sandbox workspace of db/dev/ (idempotent). */
export function devCommand(root, args) {
  if (args.length !== 1 || args[0] !== "seed") throw new Error("usage: dockctl dev seed   (`dockctl dev` alone runs the dev loop)");
  runFiles(join(root, "db/dev"), "loaded");
}

function status(dir) {
  const done = applied();
  for (const file of migrationFiles(dir)) {
    const recorded = done.get(file.name);
    const state = recorded === undefined ? "pending" : recorded === file.checksum ? "applied" : "CHANGED since applied";
    console.log(`${file.name}  ${state}`);
  }
}

export function dbCommand(root, args) {
  const [sub, ...rest] = args;
  const at = rest.indexOf("--dir");
  const dir = at >= 0 ? resolve(rest[at + 1]) : join(root, "db/migrations");
  if (sub === "migrate") migrate(dir);
  else if (sub === "status") status(dir);
  else if (sub === "psql") exec("psql", ["-X", ...rest]);
  else throw new Error("usage: dockctl db migrate [--dir DIR] | db status | db psql");
}


export function psqlScript(sql, params) {
  const vars = Object.entries(params).flatMap(([k, v]) => ["-v", `${k}=${v}`]);
  const done = spawnSync("psql", ["-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t", "-F", "\t", ...vars], {
    input: sql,
    encoding: "utf8",
  });
  if (done.status !== 0) throw new Error(`psql: ${done.stderr.trim()}`);
  return done.stdout.split("\n").filter(Boolean).map((line) => line.split("\t"));
}

function option(args, name) {
  const at = args.indexOf(name);
  if (at < 0) return null;
  const value = args[at + 1];
  if (value === undefined || value.startsWith("--")) throw new Error(`${name} needs a value`);
  args.splice(at, 2);
  return value;
}

/** Who is making an ops change: WD_OPS_ACTOR, or the account running the console. */
export function opsActor() {
  return process.env.WD_OPS_ACTOR || process.env.USER || userInfo().username;
}

export function extCommand(root, argv) {
  const args = [...argv];
  const ticket = option(args, "--ticket");
  const note = option(args, "--note");
  const [sub, slug, id] = args;
  const known = readManifests(root).filter((e) => e.manifest && !e.manifest.builtIn).map((e) => e.manifest.id);
  if (!slug || !["list", "enable", "disable"].includes(sub)) throw new Error("usage: dockctl ext list|enable|disable <slug> [<id>]");
  const workspace = psqlScript("SELECT id FROM workspaces WHERE slug = :'slug'", { slug });
  if (!workspace.length) throw new Error(`no workspace ${slug}`);
  if (sub === "list") {
    const off = new Set(psqlScript(
      "SELECT extension_id FROM workspace_extensions e JOIN workspaces w ON w.id = e.workspace_id WHERE w.slug = :'slug' AND NOT e.enabled",
      { slug },
    ).map((r) => r[0]));
    for (const ext of known) console.log(`${ext}\t${off.has(ext) ? "off" : "on"}`);
    return;
  }
  if (!known.includes(id)) throw new Error(`no extension ${id} that can be switched (${known.join(", ")})`);
  psqlScript(
    `BEGIN;
     INSERT INTO workspace_extensions (workspace_id, extension_id, enabled)
     SELECT id, :'id', :'on' FROM workspaces WHERE slug = :'slug'
     ON CONFLICT (workspace_id, extension_id) DO UPDATE SET enabled = excluded.enabled, updated_at = now();
     INSERT INTO ops_audit (actor, action, workspace_slug, target, ticket, note)
     VALUES (:'actor', :'action', :'slug', :'id', nullif(:'ticket', ''), nullif(:'note', ''));
     COMMIT;`,
    { slug, id, on: sub === "enable" ? "true" : "false", actor: opsActor(), action: `ext.${sub}`, ticket: ticket ?? "",
      note: note ?? "" },
  );
  console.log(`ext: ${id} is ${sub === "enable" ? "on" : "off"} in ${slug}`);
}
