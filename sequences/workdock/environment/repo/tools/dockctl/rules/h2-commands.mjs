// H2: palette commands are registered on both sides under the ids their manifests declare
// (ADR 0002, docs/runbooks/new-command.md).
import { existsSync } from "node:fs";
import { join } from "node:path";
import { calls, lineOf, nameOf, parse, prop, stringOf, ts } from "../lib/ast.mjs";
import { clientFile } from "../lib/manifests.mjs";

function registrations(ctx, path, method) {
  const out = new Map();
  if (!existsSync(join(ctx.root, path))) return out;
  const sf = parse(ctx.root, path);
  for (const call of calls(sf)) {
    const callee = call.expression;
    if (!ts.isPropertyAccessExpression(callee) || callee.name.text !== method.name) continue;
    if (method.object && nameOf(callee.expression) !== method.object) continue;
    if (!method.object && !ts.isIdentifier(callee.expression)) continue;
    const id = stringOf(call.arguments[0]);
    if (id === null) continue;
    if (!out.has(id)) out.set(id, []);
    out.get(id).push({ line: lineOf(sf, call), call });
  }
  return out;
}

function commandFindings(ctx) {
  const out = [];
  const declaredAnywhere = new Set(ctx.manifests.flatMap(({ manifest }) => (manifest?.commands ?? []).map((c) => c?.id)));
  for (const { dir, path, manifest } of ctx.manifests) {
    if (!manifest || !Array.isArray(manifest.commands)) continue;
    const serverPath = `extensions/${dir}/server.ts`;
    const clientName = clientFile(ctx.root, dir) ?? "client.ts";
    const clientPath = `extensions/${dir}/${clientName}`;
    const server = registrations(ctx, serverPath, { name: "command" });
    const client = registrations(ctx, clientPath, { name: "register", object: "palette" });
    const own = new Set(manifest.commands.map((c) => c?.id));

    for (const command of manifest.commands) {
      if (!command || typeof command.id !== "string") continue;
      const onServer = server.get(command.id) ?? [];
      if (command.runs === "client") {
        for (const { line } of onServer) {
          out.push({ rule: "H2-commands", path: serverPath, line, route: command.id,
            message: `registered with ext.command, but ${path} says it runs on the client` });
        }
      } else if (onServer.length === 0) {
        out.push({ rule: "H2-commands", path, entry: command.id, message: `no ext.command registration in ${serverPath}` });
      } else {
        for (const extra of onServer.slice(1)) {
          out.push({ rule: "H2-commands", path: serverPath, line: extra.line, route: command.id, message: "registered more than once" });
        }
        const { line, call } = onServer[0];
        const schemas = call.arguments[1];
        if (!schemas || !ts.isObjectLiteralExpression(schemas)) {
          out.push({ rule: "H2-commands", path: serverPath, line, route: command.id, message: "ext.command without { args, result } schemas" });
        } else {
          if (!prop(schemas, "args")) out.push({ rule: "H2-commands", path: serverPath, line, route: command.id, message: "ext.command without an args schema" });
          if (!prop(schemas, "result")) out.push({ rule: "H2-commands", path: serverPath, line, route: command.id, message: "ext.command without a result schema" });
        }
      }
      const onClient = client.get(command.id) ?? [];
      if (onClient.length === 0) {
        out.push({ rule: "H2-commands", path, entry: command.id, message: `no palette.register registration in ${clientPath}` });
      }
      for (const extra of onClient.slice(1)) {
        out.push({ rule: "H2-commands", path: clientPath, line: extra.line, route: command.id, message: "registered more than once" });
      }
    }
    for (const [file, regs] of [[serverPath, server], [clientPath, client]]) {
      for (const [id, places] of regs) {
        if (own.has(id)) continue;
        const why = declaredAnywhere.has(id) ? `which ${path} does not declare` : "which no manifest declares";
        for (const { line } of places) out.push({ rule: "H2-commands", path: file, line, message: `registers "${id}", ${why}` });
      }
    }
  }
  return out;
}

function whenFindings(ctx) {
  const out = [];
  const keys = new Set(ctx.contextKeys);
  for (const { path, manifest } of ctx.manifests) {
    for (const command of manifest?.commands ?? []) {
      if (!command || typeof command.when !== "string") continue;
      const names = command.when
        .replace(/"[^"]*"|'[^']*'/g, " ")
        .match(/[A-Za-z_][\w.]*/g) ?? [];
      for (const name of new Set(names)) {
        if (name === "true" || name === "false" || keys.has(name)) continue;
        out.push({ rule: "H2-when", path, entry: command.id,
          message: `when uses "${name}", which packages/client/src/palette/context.ts does not declare` });
      }
    }
  }
  return out;
}

export const rules = [
  { id: "H2-commands", run: commandFindings },
  { id: "H2-when", run: whenFindings },
];
