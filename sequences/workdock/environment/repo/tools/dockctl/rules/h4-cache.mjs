// H4: the normalized client cache (ADR 0004, ADR 0006). Entities carry `type` and `id`; queries
// use the key families of cache/keys.ts; writes declare what they invalidate; one fetch caller.
import {
  calls, isSource, lineOf, listFiles, nameOf, parse, prop, stringOf, topLevelConsts, ts, unwrap,
} from "../lib/ast.mjs";
import { apiRouteFiles, routesIn } from "./h3-permissions.mjs";

const KEYS = "packages/client/src/cache/keys.ts";
const HTTP = "packages/client/src/api/http.ts";

function clientFiles(ctx) {
  return [
    ...listFiles(ctx.root, "packages/client/src", isSource),
    ...ctx.manifests.flatMap(({ dir }) =>
      listFiles(ctx.root, `extensions/${dir}`, (p) => isSource(p) && (/\/client\.tsx?$/.test(p) || p.endsWith(".tsx")))),
  ];
}

function queryKeyFindings(ctx) {
  const out = [];
  for (const path of clientFiles(ctx)) {
    const sf = parse(ctx.root, path);
    for (const call of calls(sf)) {
      if (nameOf(call.expression) !== "useQuery") continue;
      const key = call.arguments[0];
      const built = key && ts.isCallExpression(key) && ts.isPropertyAccessExpression(key.expression) &&
        nameOf(key.expression.expression) === "keys";
      if (!built) out.push({ rule: "H4-query-keys", path, line: lineOf(sf, call), message: "useQuery key is not built from cache/keys.ts" });
    }
  }
  return out;
}

function invalidateFindings(ctx) {
  const out = [];
  const families = new Set(ctx.families);
  for (const path of clientFiles(ctx)) {
    const sf = parse(ctx.root, path);
    for (const call of calls(sf)) {
      if (nameOf(call.expression) !== "useMutation") continue;
      const line = lineOf(sf, call);
      const list = prop(call.arguments[0], "invalidates");
      if (!list) {
        out.push({ rule: "H4-invalidates", path, line, message: "useMutation without invalidates" });
        continue;
      }
      const array = unwrap(list);
      if (!ts.isArrayLiteralExpression(array)) {
        out.push({ rule: "H4-invalidates", path, line, message: "invalidates is not a list of key families" });
        continue;
      }
      for (const element of array.elements) {
        const family = stringOf(element);
        if (family === null) out.push({ rule: "H4-invalidates", path, line, message: "invalidates is not a list of key families" });
        else if (!families.has(family)) {
          out.push({ rule: "H4-invalidates", path, line, message: `invalidates "${family}", which is not a key family in ${KEYS}` });
        }
      }
    }
  }
  for (const { path, manifest } of ctx.manifests) {
    for (const command of manifest?.commands ?? []) {
      for (const family of Array.isArray(command?.invalidates) ? command.invalidates : []) {
        if (!families.has(family)) {
          out.push({ rule: "H4-invalidates", path, entry: command.id, message: `invalidates "${family}", which is not a key family in ${KEYS}` });
        }
      }
    }
  }
  return out;
}

function fetchFindings(ctx) {
  const out = [];
  for (const path of clientFiles(ctx)) {
    if (path === HTTP) continue;
    const sf = parse(ctx.root, path);
    for (const call of calls(sf)) {
      const name = nameOf(call.expression);
      if (name === "fetch" || name === "window.fetch" || name === "globalThis.fetch") {
        out.push({ rule: "H4-fetch", path, line: lineOf(sf, call), message: `fetch outside ${HTTP}` });
      }
    }
  }
  return out;
}

// --- schema shapes -------------------------------------------------------------------------------
// A TypeBox schema expression read as data: object (with its properties), array, literal, union,
// or leaf (anything else). Names resolve to top-level consts of the route file, then of the shared
// schemas.

const LEAF = { kind: "leaf" };

export function schemaTable(ctx, files) {
  const table = new Map();
  for (const path of files) {
    for (const [name, node] of topLevelConsts(parse(ctx.root, path))) if (!table.has(name)) table.set(name, node);
  }
  return table;
}

export function shapeOf(node, tables, seen = new Set()) {
  node = unwrap(node);
  if (!node) return LEAF;
  if (ts.isIdentifier(node)) {
    for (const table of tables) {
      if (table.has(node.text)) {
        if (seen.has(node.text)) return LEAF;
        return shapeOf(table.get(node.text), tables, new Set([...seen, node.text]));
      }
    }
    return LEAF;
  }
  if (!ts.isCallExpression(node)) return LEAF;
  const callee = nameOf(node.expression);
  const [first] = node.arguments;
  switch (callee) {
    case "Type.Object": {
      const props = {};
      if (first && ts.isObjectLiteralExpression(first)) {
        for (const p of first.properties) {
          if (!p.name) continue;
          const key = p.name.text ?? p.name.getText();
          if (ts.isPropertyAssignment(p)) props[key] = shapeOf(p.initializer, tables, seen);
          else if (ts.isShorthandPropertyAssignment(p)) props[key] = shapeOf(p.name, tables, seen);
        }
      }
      return { kind: "object", props };
    }
    case "Type.Array":
      return { kind: "array", items: shapeOf(first, tables, seen) };
    case "Type.Literal":
      return { kind: "literal", value: stringOf(first) };
    case "Type.Optional":
    case "Type.Readonly":
      return shapeOf(first, tables, seen);
    case "Type.Union":
      return first && ts.isArrayLiteralExpression(first)
        ? { kind: "union", of: first.elements.map((e) => shapeOf(e, tables, seen)) }
        : LEAF;
    case "Type.Intersect":
    case "Type.Composite": {
      const props = {};
      if (first && ts.isArrayLiteralExpression(first)) {
        for (const e of first.elements) Object.assign(props, shapeOf(e, tables, seen).props ?? {});
      }
      return { kind: "object", props };
    }
    default:
      if (callee && callee.startsWith("Type.")) return LEAF;
      return node.arguments.length === 1 ? { kind: "union", of: [shapeOf(first, tables, seen), LEAF] } : LEAF;
  }
}

/** True when the shape is an object (or a union with one) that has `id` but no `type` literal. */
export function lacksType(shape) {
  if (shape.kind === "union") return shape.of.some(lacksType);
  if (shape.kind !== "object" || !shape.props.id) return false;
  const type = shape.props.type;
  return !type || type.kind !== "literal" || typeof type.value !== "string";
}

function entityShapeFindings(ctx) {
  const out = [];
  const shared = schemaTable(ctx, listFiles(ctx.root, "packages/shared/src", isSource));
  for (const path of apiRouteFiles(ctx.root).filter((p) => p.startsWith("packages/api/src/routes/"))) {
    const sf = parse(ctx.root, path);
    const tables = [schemaTable(ctx, [path]), shared];
    for (const route of routesIn(sf)) {
      if (route.method !== "GET" || !route.options) continue;
      const response = prop(prop(route.options, "schema"), "response");
      const schema = prop(response, "200");
      if (!schema) continue;
      const name = ts.isIdentifier(unwrap(schema)) ? unwrap(schema).text : "inline schema";
      const shape = shapeOf(schema, tables);
      const where = { rule: "H4-entity-shape", path, line: route.line, route: `${route.method} ${route.path}` };
      if (lacksType(shape)) out.push({ ...where, message: `response 200 ${name} has id but no type literal` });
      if (shape.kind === "array" && lacksType(shape.items)) {
        const itemName = ts.isCallExpression(unwrap(schema)) && unwrap(schema).arguments[0] && ts.isIdentifier(unwrap(schema).arguments[0])
          ? unwrap(schema).arguments[0].text
          : name;
        out.push({ ...where, message: `response 200 item ${itemName} has id but no type literal` });
      }
    }
  }
  return out;
}

export const rules = [
  { id: "H4-query-keys", run: queryKeyFindings },
  { id: "H4-invalidates", run: invalidateFindings },
  { id: "H4-fetch", run: fetchFindings },
  { id: "H4-entity-shape", run: entityShapeFindings },
];

