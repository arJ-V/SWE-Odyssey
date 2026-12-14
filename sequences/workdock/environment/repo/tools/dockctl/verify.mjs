// `dockctl verify`: the gate. It reads the repository only (no database, no build) and prints one
// line per finding, sorted by rule, path and line; exempt items (tools/dockctl/legacy-allowlist.json)
// as EXEMPT lines; a summary on stderr. Exit 1 when anything FAILs.
//
//   dockctl verify [--json] [--rule ID] [--root DIR] [--tables DIR]
//
// --root checks another tree; --tables takes the house tables (the legacy allowlist) from another
// tree instead of the checked one.
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { constKeys, readJson } from "./lib/ast.mjs";
import { readManifests } from "./lib/manifests.mjs";
import { rules as h1 } from "./rules/h1-registry.mjs";
import { rules as h2 } from "./rules/h2-commands.mjs";
import { rules as h3 } from "./rules/h3-permissions.mjs";
import { rules as h4 } from "./rules/h4-cache.mjs";
import { rules as h5 } from "./rules/h5-activity.mjs";
import { rules as h6 } from "./rules/h6-openapi.mjs";

export const RULES = [...h1, ...h2, ...h3, ...h4, ...h5, ...h6];
const ALLOWLIST = "tools/dockctl/legacy-allowlist.json";

function context(root, tables) {
  const allowlistRoot = tables ?? root;
  const allowlist = existsSync(join(allowlistRoot, ALLOWLIST)) ? readJson(allowlistRoot, ALLOWLIST).exemptions ?? [] : [];
  return {
    root,
    allowlist,
    manifests: readManifests(root),
    permissions: constKeys(root, "packages/shared/src/permissions.ts", "PERMISSIONS"),
    publicRoutes: constKeys(root, "packages/shared/src/permissions.ts", "PUBLIC_ROUTES"),
    roles: constKeys(root, "packages/shared/src/roles.ts", "ROLES"),
    families: constKeys(root, "packages/client/src/cache/keys.ts", "FAMILIES"),
    contextKeys: constKeys(root, "packages/client/src/palette/context.ts", "CONTEXT_KEYS"),
  };
}

function place(f) {
  return `${f.path}${f.line ? `:${f.line}` : ""}${f.entry ? `#${f.entry}` : ""}${f.route ? ` ${f.route}` : ""}`;
}

function compare(a, b) {
  return a.rule.localeCompare(b.rule) || a.path.localeCompare(b.path) || (a.line ?? 0) - (b.line ?? 0) ||
    place(a).localeCompare(place(b)) || a.message.localeCompare(b.message);
}

export function runVerify(root, { rule = null, tables = null } = {}) {
  const ctx = context(root, tables);
  const selected = rule ? RULES.filter((r) => r.id === rule) : RULES;
  if (rule && selected.length === 0) throw new Error(`no rule ${rule} (rules: ${RULES.map((r) => r.id).join(", ")})`);
  const findings = [];
  for (const r of selected) {
    try {
      findings.push(...r.run(ctx));
    } catch (error) {
      findings.push({ rule: r.id, path: "tools/dockctl", message: `rule failed: ${error.message}` });
    }
  }
  findings.sort(compare);
  const failures = [];
  const exempt = new Map();
  for (const finding of findings) {
    const entry = ctx.allowlist.find((e) => e.path === finding.path && (e.rules ?? []).includes(finding.rule));
    if (!entry) {
      failures.push(finding);
      continue;
    }
    const key = `${finding.rule} ${finding.path}`;
    if (!exempt.has(key)) exempt.set(key, { ...finding, count: 0 });
    exempt.get(key).count++;
  }
  return { rules: selected.map((r) => r.id), failures, exempt: [...exempt.values()] };
}

export function verifyCommand(defaultRoot, args) {
  let json = false;
  let rule = null;
  let root = defaultRoot;
  let tables = null;
  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--json") json = true;
    else if (args[i] === "--rule") rule = args[++i];
    else if (args[i] === "--root") root = resolve(args[++i]);
    else if (args[i] === "--tables") tables = resolve(args[++i]);
    else throw new Error(`verify: unknown argument ${args[i]}`);
  }
  const result = runVerify(root, { rule, tables });
  if (json) {
    process.stdout.write(JSON.stringify(result, null, 2) + "\n");
  } else {
    for (const f of result.failures) process.stdout.write(`FAIL ${f.rule} ${place(f)}: ${f.message}\n`);
    for (const e of result.exempt) {
      const more = e.count > 1 ? ` (and ${e.count - 1} more)` : "";
      process.stdout.write(`EXEMPT ${e.rule} ${e.path}${e.line ? `:${e.line}` : ""}: ${e.message}${more} (${ALLOWLIST})\n`);
    }
  }
  process.stderr.write(
    `verify: ${result.rules.length} rule(s), ${result.failures.length} finding(s), ${result.exempt.length} exempt\n`,
  );
  return result.failures.length ? 1 : 0;
}
