// `dockctl deploy --all | --component deps|db|seed|build [...]`: brings the local stack to the
// tree's state. Idempotent; components run in this order.
//
//   deps    pnpm install --offline --frozen-lockfile (from the machine's pnpm store)
//   db      pending migrations (db/migrations)
//   seed    db/seed/*.sql: reference data only (idempotent)
//   build   tsc -b, then vite build of the client: what `serve` runs
//
// `dockctl deploy --rehearse [--empty]`: the db and seed steps on a scratch database instead of
// yours, made afresh each time (docs/runbooks/migrations.md):
//
//   --rehearse           workdock_rehearse, a copy of production as this environment started
//                        (template workdock_production): what the release will meet
//   --rehearse --empty   workdock_rehearse_empty, a database with no data and nothing the
//                        migrations did not make (template workdock_empty): what a new developer's
//                        or CI's database is
import { spawnSync } from "node:child_process";
import { rmSync } from "node:fs";
import { join } from "node:path";
import { migrate, seed } from "./db.mjs";
import { exec } from "./run.mjs";

export const COMPONENTS = ["deps", "db", "seed", "build"];

function build(root) {
  for (const dir of ["packages/shared/dist", "packages/api/dist", "extensions/dist", "packages/client/dist",
    "packages/client/node_modules/.tmp"]) {
    rmSync(join(root, dir), { recursive: true, force: true });
  }
  exec(join(root, "node_modules/.bin/tsc"), ["-b", "tsconfig.json"], { cwd: root });
  exec(join(root, "packages/client/node_modules/.bin/vite"), ["build", "--config", "packages/client/vite.config.ts",
    "--logLevel", "warn"], { cwd: root });
}

const STEPS = {
  deps: (root) => exec("pnpm", ["install", "--offline", "--frozen-lockfile", "--reporter=append-only"], { cwd: root }),
  db: (root) => migrate(join(root, "db/migrations")),
  seed: (root) => seed(root),
  build,
};

const REHEARSALS = {
  production: { database: "workdock_rehearse", template: "workdock_production", what: "a copy of production" },
  empty: { database: "workdock_rehearse_empty", template: "workdock_empty", what: "an empty database" },
};

/** A statement on the maintenance database (a database cannot be dropped from inside itself). */
function maintenance(sql) {
  const done = spawnSync("psql", ["-X", "-q", "-v", "ON_ERROR_STOP=1", "-c", sql], {
    encoding: "utf8",
    env: { ...process.env, PGDATABASE: "postgres" },
  });
  if (done.error) throw new Error(`psql: ${done.error.message}`);
  if (done.status !== 0) throw new Error(done.stderr.trim());
}

function rehearse(root, kind) {
  const { database, template, what } = REHEARSALS[kind];
  const started = Date.now();
  console.log(`rehearse: making ${database}, ${what} (template ${template})`);
  maintenance(`DROP DATABASE IF EXISTS ${database} WITH (FORCE)`);
  maintenance(`CREATE DATABASE ${database} TEMPLATE ${template} STRATEGY FILE_COPY`);
  const own = process.env.PGDATABASE;
  process.env.PGDATABASE = database;
  try {
    for (const name of ["db", "seed"]) {
      console.log(`rehearse: ${name}`);
      STEPS[name](root);
    }
  } finally {
    if (own === undefined) delete process.env.PGDATABASE;
    else process.env.PGDATABASE = own;
  }
  console.log(`rehearse: db, seed done on ${database} in ${((Date.now() - started) / 1000).toFixed(1)}s; ` +
    `look at it with PGDATABASE=${database} psql (your database is unchanged)`);
}

export function deployCommand(root, args) {
  if (args[0] === "--rehearse") {
    const rest = args.slice(1);
    if (rest.length > 1 || (rest.length === 1 && rest[0] !== "--empty")) {
      throw new Error("usage: dockctl deploy --rehearse [--empty]");
    }
    rehearse(root, rest.length ? "empty" : "production");
    return;
  }
  let selected;
  if (args.length === 1 && args[0] === "--all") selected = COMPONENTS;
  else {
    selected = [];
    for (let i = 0; i < args.length; i++) {
      if (args[i] !== "--component" || !COMPONENTS.includes(args[i + 1])) {
        throw new Error(`usage: dockctl deploy --all | --component ${COMPONENTS.join("|")} [--component ...] | --rehearse [--empty]`);
      }
      selected.push(args[++i]);
    }
    if (!selected.length) throw new Error(`usage: dockctl deploy --all | --component ${COMPONENTS.join("|")}`);
  }
  const started = Date.now();
  for (const name of COMPONENTS.filter((c) => selected.includes(c))) {
    const t = Date.now();
    console.log(`deploy: ${name}`);
    STEPS[name](root);
    console.log(`deploy: ${name} done in ${((Date.now() - t) / 1000).toFixed(1)}s`);
  }
  console.log(`deploy: ${selected.join(", ")} done in ${((Date.now() - started) / 1000).toFixed(1)}s`);
}
