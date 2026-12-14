// H1: the extension registry (ADR 0001, docs/runbooks/new-extension.md).
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, normalize } from "node:path";
import { importsOf, isSource, listFiles, parse } from "../lib/ast.mjs";
import { API_REGISTRY, CLIENT_REGISTRY, renderApiRegistry, renderClientRegistry } from "../lib/manifests.mjs";

const TOP = new Set(["id", "name", "version", "description", "builtIn", "commands", "routes"]);
const COMMAND = new Set(["id", "title", "permission", "invalidates", "when", "runs", "activity"]);
const ROUTE = new Set(["method", "path", "permission"]);
const METHODS = new Set(["GET", "POST", "PUT", "PATCH", "DELETE"]);

function manifestFindings(ctx) {
  const out = [];
  const seen = new Map();
  for (const { dir, path, manifest, error } of ctx.manifests) {
    const fail = (message, entry) => out.push({ rule: "H1-manifest", path, entry, message });
    if (error) {
      fail(error);
      continue;
    }
    if (typeof manifest !== "object" || manifest === null || Array.isArray(manifest)) {
      fail("is not a JSON object");
      continue;
    }
    for (const key of Object.keys(manifest)) if (!TOP.has(key)) fail(`unknown field "${key}"`);
    if (manifest.id !== dir) fail(`id ${JSON.stringify(manifest.id)} is not the directory name "${dir}"`);
    if (typeof manifest.name !== "string" || !manifest.name) fail("name is missing");
    if (typeof manifest.version !== "string" || !/^\d+\.\d+\.\d+$/.test(manifest.version)) fail("version is not semver (x.y.z)");
    if (manifest.builtIn !== undefined && typeof manifest.builtIn !== "boolean") fail("builtIn is not a boolean");
    if (!Array.isArray(manifest.commands)) fail("commands is not a list");
    if (!Array.isArray(manifest.routes)) fail("routes is not a list");
    (Array.isArray(manifest.commands) ? manifest.commands : []).forEach((command, i) => {
      const entry = `commands[${i}]`;
      if (typeof command !== "object" || command === null) return fail("is not an object", entry);
      for (const key of Object.keys(command)) if (!COMMAND.has(key)) fail(`unknown field "${key}"`, entry);
      if (typeof command.id !== "string" || !command.id.startsWith(`${dir}.`) || command.id.length <= dir.length + 1) {
        fail(`command id ${JSON.stringify(command.id)} is not prefixed with "${dir}."`, entry);
      } else if (seen.has(command.id)) {
        fail(`command id "${command.id}" is also declared by ${seen.get(command.id)}`, entry);
      } else {
        seen.set(command.id, path);
      }
      if (typeof command.title !== "string" || !command.title) fail("title is missing", entry);
      if (typeof command.permission !== "string") fail("permission is missing", entry);
      if (!Array.isArray(command.invalidates) || command.invalidates.some((f) => typeof f !== "string")) {
        fail("invalidates is not a list of strings", entry);
      }
      if (command.when !== undefined && typeof command.when !== "string") fail("when is not a string", entry);
      if (command.runs !== undefined && !["server", "client"].includes(command.runs)) fail('runs is not "server" or "client"', entry);
    });
    (Array.isArray(manifest.routes) ? manifest.routes : []).forEach((route, i) => {
      const entry = `routes[${i}]`;
      if (typeof route !== "object" || route === null) return fail("is not an object", entry);
      for (const key of Object.keys(route)) if (!ROUTE.has(key)) fail(`unknown field "${key}"`, entry);
      if (!METHODS.has(route.method)) fail(`method ${JSON.stringify(route.method)} is not GET, POST, PUT, PATCH or DELETE`, entry);
      if (typeof route.path !== "string" || !route.path.startsWith(`/api/w/:ws/ext/${dir}/`)) {
        fail(`route path ${JSON.stringify(route.path)} is not under /api/w/:ws/ext/${dir}/`, entry);
      }
      if (typeof route.permission !== "string") fail("permission is missing", entry);
    });
  }
  return out;
}

function importIds(text) {
  return new Set([...text.matchAll(/extensions\/([a-z0-9-]+)\/(?:server|client)/g)].map((m) => m[1]));
}

function generatedFindings(ctx) {
  const out = [];
  for (const [path, render] of [
    [API_REGISTRY, renderApiRegistry],
    [CLIENT_REGISTRY, renderClientRegistry],
  ]) {
    const expected = render(ctx.root);
    if (!existsSync(join(ctx.root, path))) {
      out.push({ rule: "H1-generated", path, message: "is missing" });
      continue;
    }
    const actual = readFileSync(join(ctx.root, path), "utf8");
    if (actual === expected) continue;
    const want = importIds(expected);
    const have = importIds(actual);
    const missing = [...want].filter((id) => !have.has(id));
    const extra = [...have].filter((id) => !want.has(id));
    const detail = missing.length
      ? ` (extension "${missing[0]}" missing)`
      : extra.length
        ? ` (extension "${extra[0]}" has no manifest)`
        : " (manifest content differs)";
    out.push({ rule: "H1-generated", path, message: `does not match extensions/*/manifest.json${detail}` });
  }
  return out;
}

function importFindings(ctx) {
  const out = [];
  for (const { dir } of ctx.manifests) {
    for (const path of listFiles(ctx.root, `extensions/${dir}`, isSource)) {
      const client = /\/client\.tsx?$/.test(path) || path.endsWith(".tsx");
      for (const { spec, line } of importsOf(parse(ctx.root, path))) {
        if (spec === "@workdock/shared") continue;
        if (client && spec === "react") continue;
        if (spec && spec.startsWith(".")) {
          const target = normalize(join(dirname(path), spec)).replace(/\\/g, "/");
          if (target.startsWith(`extensions/${dir}/`)) continue;
        }
        const allowed = client ? "@workdock/shared, react and their own files" : "@workdock/shared and their own files";
        out.push({ rule: "H1-imports", path, line, message: `imports "${spec}"; extensions may import ${allowed}` });
      }
    }
  }
  return out;
}

export const rules = [
  { id: "H1-manifest", run: manifestFindings },
  { id: "H1-generated", run: generatedFindings },
  { id: "H1-imports", run: importFindings },
];
