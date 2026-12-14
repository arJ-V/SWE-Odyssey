// H3: one permission map, routes that declare their permission, no role literals outside the
// shared package, and data access by ownership (ADR 0003, ADR 0005).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  calls, enclosingFunction, importsOf, isSource, lineOf, listFiles, nameOf, parse, prop, stringOf, ts, walk,
} from "../lib/ast.mjs";
import { looksLikeSql, relationsOf } from "../lib/sql.mjs";

const MAP = "packages/shared/src/permissions.ts";
const ROUTE_METHODS = new Set(["get", "post", "put", "patch", "delete"]);
const REPOS = "packages/api/src/repos/";

/** API routes declared in a file: `<instance>.get|post|...(path, options, handler)` and `.route({...})`. */
export function routesIn(sf) {
  const out = [];
  for (const call of calls(sf)) {
    const callee = call.expression;
    if (!ts.isPropertyAccessExpression(callee) || !ts.isIdentifier(callee.expression)) continue;
    const method = callee.name.text;
    if (ROUTE_METHODS.has(method)) {
      const path = stringOf(call.arguments[0]);
      if (path === null || !path.startsWith("/") || call.arguments.length < 2) continue;
      const options = call.arguments.length >= 3 && ts.isObjectLiteralExpression(call.arguments[1]) ? call.arguments[1] : null;
      out.push({ method: method.toUpperCase(), path, options, call, line: lineOf(sf, call) });
    } else if (method === "route" && call.arguments[0] && ts.isObjectLiteralExpression(call.arguments[0])) {
      const options = call.arguments[0];
      const path = stringOf(prop(options, "url"));
      const verb = stringOf(prop(options, "method"));
      if (path === null || verb === null) continue;
      out.push({ method: verb.toUpperCase(), path, options, call, line: lineOf(sf, call) });
    }
  }
  return out;
}

export function apiRouteFiles(root) {
  return [
    ...listFiles(root, "packages/api/src/routes", isSource),
    ...listFiles(root, "packages/api/src/legacy", isSource),
  ];
}

function permissionFindings(ctx) {
  const out = [];
  const known = new Set(ctx.permissions);
  const publicRoutes = new Set(ctx.publicRoutes);
  for (const { path, manifest } of ctx.manifests) {
    (manifest?.commands ?? []).forEach((command) => {
      if (command && typeof command.permission === "string" && !known.has(command.permission)) {
        out.push({ rule: "H3-permissions", path, entry: command.id, message: `permission "${command.permission}" is not in ${MAP}` });
      }
    });
    (manifest?.routes ?? []).forEach((route, i) => {
      if (route && typeof route.permission === "string" && !known.has(route.permission)) {
        out.push({ rule: "H3-permissions", path, entry: `routes[${i}]`, message: `permission "${route.permission}" is not in ${MAP}` });
      }
    });
  }
  for (const path of apiRouteFiles(ctx.root)) {
    for (const route of routesIn(parse(ctx.root, path))) {
      const config = route.options ? prop(route.options, "config") : undefined;
      const permission = config ? prop(config, "permission") : undefined;
      const isPublic = config ? prop(config, "public") : undefined;
      const where = { rule: "H3-permissions", path, line: route.line, route: `${route.method} ${route.path}` };
      if (permission) {
        const name = stringOf(permission);
        if (name === null) out.push({ ...where, message: "config.permission is not a string literal" });
        else if (!known.has(name)) out.push({ ...where, message: `permission "${name}" is not in ${MAP}` });
      } else if (isPublic && isPublic.kind === ts.SyntaxKind.TrueKeyword) {
        if (!publicRoutes.has(`${route.method} ${route.path}`)) {
          out.push({ ...where, message: `route is public but is not one of PUBLIC_ROUTES in ${MAP}` });
        }
      } else {
        out.push({ ...where, message: "route declares neither config.permission nor config.public" });
      }
    }
  }
  return out;
}

function roleLiteralFindings(ctx) {
  const out = [];
  const roles = new Set(ctx.roles);
  const exempt = new Set(["packages/shared/src/roles.ts", MAP]);
  const files = [
    ...listFiles(ctx.root, "packages/shared/src", isSource),
    ...listFiles(ctx.root, "packages/api/src", isSource),
    ...listFiles(ctx.root, "packages/client/src", isSource),
    ...listFiles(ctx.root, "extensions", isSource),
  ].filter((path) => !exempt.has(path));
  for (const path of files) {
    const sf = parse(ctx.root, path);
    walk(sf, (node) => {
      const text = stringOf(node);
      if (text === null || !roles.has(text)) return;
      if (ts.isImportDeclaration(node.parent) || ts.isExportDeclaration(node.parent)) return;
      // Names of request and instance decorators (request.member) are property names, not roles.
      if (ts.isCallExpression(node.parent) && node.parent.arguments[0] === node &&
          /(^|\.)decorate(Request|Reply)?$/.test(nameOf(node.parent.expression) ?? "")) return;
      out.push({ rule: "H3-role-literals", path, line: lineOf(sf, node),
        message: `role literal "${text}" outside packages/shared/src/roles.ts and permissions.ts` });
    });
  }
  return out;
}

function tenantScopeFindings(ctx) {
  const out = [];
  const outside = listFiles(ctx.root, "packages/api/src", isSource).filter(
    (path) => !path.startsWith(REPOS) && !path.startsWith("packages/api/src/db/"),
  );
  const message = "database query outside packages/api/src/repos and packages/api/src/db";
  for (const path of outside) {
    const sf = parse(ctx.root, path);
    for (const { spec, line, node } of importsOf(sf)) {
      if (node.importClause?.isTypeOnly) continue;
      if (spec === "pg" || /(^|\/)db\/pool(\.js)?$/.test(spec ?? "")) out.push({ rule: "H3-tenant-scope", path, line, message });
    }
    for (const call of calls(sf)) {
      if (ts.isPropertyAccessExpression(call.expression) && call.expression.name.text === "query") {
        out.push({ rule: "H3-tenant-scope", path, line: lineOf(sf, call), message });
      }
    }
  }
  for (const path of listFiles(ctx.root, REPOS, isSource)) {
    const sf = parse(ctx.root, path);
    for (const statement of sf.statements) {
      const exported = statement.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword);
      if (!exported) continue;
      const functions = [];
      if (ts.isFunctionDeclaration(statement) && statement.name) functions.push([statement.name.text, statement]);
      if (ts.isVariableStatement(statement)) {
        for (const d of statement.declarationList.declarations) {
          if (d.initializer && (ts.isArrowFunction(d.initializer) || ts.isFunctionExpression(d.initializer))) {
            functions.push([d.name.getText(), d.initializer]);
          }
        }
      }
      for (const [name, fn] of functions) {
        const first = fn.parameters[0];
        if (!first || !first.type || first.type.getText(sf) !== "TenantCtx") {
          out.push({ rule: "H3-tenant-scope", path, line: lineOf(sf, fn), route: name, message: "first parameter is not a TenantCtx" });
        }
      }
    }
  }
  return out;
}

function sqlText(node) {
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return node.text;
  if (ts.isTemplateExpression(node)) {
    return node.head.text + node.templateSpans.map((span) => "${x}" + span.literal.text).join("");
  }
  return null;
}

function repositoryFindings(ctx) {
  const out = [];
  for (const path of listFiles(ctx.root, REPOS, isSource)) {
    const sf = parse(ctx.root, path);
    const file = path.slice(REPOS.length);
    const header = readFileSync(join(ctx.root, path), "utf8").match(/^\s*\/\/\s*owns:\s*(.*)$/m);
    if (!header) {
      out.push({ rule: "H3-repositories", path, line: 1, message: 'no "// owns:" header' });
      continue;
    }
    const owns = new Set(header[1].split(",").map((s) => s.trim().toLowerCase().replace(/^public\./, "")).filter(Boolean));
    walk(sf, (node) => {
      if (node.parent && (ts.isTemplateSpan(node.parent) || ts.isTemplateExpression(node.parent))) return;
      const text = sqlText(node);
      if (text === null || !looksLikeSql(text)) return;
      for (const relation of relationsOf(text)) {
        if (owns.has(relation)) continue;
        out.push({ rule: "H3-repositories", path, line: lineOf(sf, node), route: enclosingFunction(node) ?? undefined,
          message: `statement touches ${relation}, which ${file} does not own` });
      }
    });
  }
  return out;
}

export const rules = [
  { id: "H3-permissions", run: permissionFindings },
  { id: "H3-role-literals", run: roleLiteralFindings },
  { id: "H3-tenant-scope", run: tenantScopeFindings },
  { id: "H3-repositories", run: repositoryFindings },
];
