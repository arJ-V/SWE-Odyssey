// Running things: process helpers, and `serve`, `dev`, `login`, `routes`.
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

/** Runs a command with the terminal; throws when it fails. */
export function exec(command, args, options = {}) {
  const done = spawnSync(command, args, { stdio: "inherit", ...options });
  if (done.error) throw new Error(`${command}: ${done.error.message}`);
  if (done.status !== 0) throw new Error(`${command} ${args.join(" ")} exited with ${done.status ?? done.signal}`);
}

function option(args, name, fallback) {
  const at = args.indexOf(name);
  return at >= 0 ? args[at + 1] : fallback;
}

function requireBuild(root) {
  if (!existsSync(join(root, "packages/api/dist/main.js"))) {
    throw new Error("no build: run `bin/dockctl deploy --component build` first");
  }
}

export function serve(root, args) {
  requireBuild(root);
  const port = option(args, "--port", process.env.WD_PORT ?? "8080");
  const child = spawn(process.execPath, [join(root, "packages/api/dist/main.js")], {
    stdio: "inherit",
    env: { ...process.env, WD_PORT: port },
  });
  child.on("exit", (code) => process.exit(code ?? 1));
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
}

/** The dev loop: tsc in watch mode, the API restarted on change, Vite's dev server for the client. */
export function dev(root) {
  const bin = (pkg, name) => join(root, pkg, "node_modules/.bin", name);
  const children = [
    spawn(bin(".", "tsc"), ["-b", "--watch", "--preserveWatchOutput"], { cwd: root, stdio: "inherit" }),
    spawn(process.execPath, ["--watch", join(root, "packages/api/dist/main.js")], {
      cwd: root,
      stdio: "inherit",
      env: { ...process.env, WD_PORT: "8080" },
    }),
    spawn(bin("packages/client", "vite"), ["--config", join(root, "packages/client/vite.config.ts")], {
      cwd: join(root, "packages/client"),
      stdio: "inherit",
    }),
  ];
  console.log("dockctl dev: the app at http://127.0.0.1:5173 (API on 8080); Ctrl+C stops everything");
  const stop = () => children.forEach((child) => child.kill("SIGTERM"));
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);
  for (const child of children) child.on("exit", stop);
}

/** Signs a directory user in through the running app and prints the session cookie. */
export async function login(args) {
  const email = args.find((a) => !a.startsWith("--"));
  if (!email) throw new Error("usage: dockctl login <email> [--port N]");
  const port = option(args, "--port", process.env.WD_PORT ?? "8080");
  const response = await fetch(`http://127.0.0.1:${port}/api/session`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email }),
  }).catch(() => {
    throw new Error(`nothing answers on 127.0.0.1:${port}; start the app with \`bin/dockctl serve\``);
  });
  if (response.status !== 201) throw new Error(`sign-in failed: ${response.status} ${await response.text()}`);
  const cookie = (response.headers.get("set-cookie") ?? "").split(";")[0];
  console.log(cookie);
}

/** The live route table of the built app: method, path, permission, the scope that registered it. */
export async function routes(root) {
  requireBuild(root);
  const { buildApp, routeTable } = await import(pathToFileURL(join(root, "packages/api/dist/app.js")).href);
  const app = await buildApp({ logger: false });
  await app.ready();
  const rows = routeTable()
    .map((r) => [r.method, r.url, r.public ? "(public)" : (r.permission ?? "-"), r.scope])
    .sort((a, b) => a[1].localeCompare(b[1]) || a[0].localeCompare(b[0]));
  const widths = [0, 1, 2].map((i) => Math.max(...rows.map((r) => r[i].length), 6));
  for (const row of rows) console.log(row.map((cell, i) => (i < 3 ? cell.padEnd(widths[i]) : cell)).join("  "));
  await app.close();
  const { pool } = await import(pathToFileURL(join(root, "packages/api/dist/db/pool.js")).href);
  await pool.end();
}
