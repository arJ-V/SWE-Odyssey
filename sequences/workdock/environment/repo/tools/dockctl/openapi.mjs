// `dockctl openapi`: the public API's contract, docs/api/openapi.json (docs/adr/0010-public-api.md),
// written from the source the API is built from, read as data like the gate reads it (nothing is
// imported, built or run):
//
//   - the core routes: `<instance>.get|post|put|patch|delete(path, options, handler)` in
//     packages/api/src/routes/*.ts and packages/api/src/legacy/*.ts, with `options.schema`
//     (params, querystring, body, response) and `options.config` (permission or public);
//   - every server command of every extension manifest: POST /api/w/{ws}/cmd/<id>, with the `args`
//     and `result` schemas its `ext.command(id, { args, result }, ...)` call names;
//   - every route an extension manifest declares, with its permission (their answers are the
//     extension's own: not described);
//   - the TypeBox schemas those name, evaluated from the source. An object schema exported from
//     packages/shared/src/schemas/ is a component (`#/components/schemas/<name>`, the export's name
//     without "Schema"); everything else is written in place. A `/** ... */` comment on such an
//     export, or on a property of an object schema, is its `description`.
//
// The output is deterministic: keys sorted at every level, two-space indentation, a final newline,
// and no time, host name or file path in it, so `H6-openapi` (rules/h6-openapi.mjs) compares bytes.
// A schema written with something this reader does not evaluate is an error naming the file and
// line: keep schemas to Type.* calls, consts, plain helper functions and array `.map`.
//
//   dockctl openapi           write docs/api/openapi.json
//   dockctl openapi --check   exit 1 when the committed file differs from what would be written
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, posix } from "node:path";
import { isSource, lineOf, listFiles, parse, prop, stringOf, ts, unwrap } from "./lib/ast.mjs";
import { readManifests } from "./lib/manifests.mjs";
import { apiRouteFiles, routesIn } from "./rules/h3-permissions.mjs";

export const SPEC = "docs/api/openapi.json";
const SHARED = "packages/shared/src";
const SCHEMA_FILES = `${SHARED}/schemas/`;
const METHODS = ["get", "put", "post", "patch", "delete"];

/** A source construct the reader does not evaluate; carries where it is. */
export class SpecError extends Error {
  constructor(path, line, message) {
    super(`${path}:${line}: ${message}`);
    this.path = path;
    this.line = line;
    this.reason = message;
  }
}

// --- values -------------------------------------------------------------------------------------
// The reader's values are plain JavaScript values (strings, numbers, booleans, null, arrays, plain
// objects), closures (`{ closure }`), the TypeBox namespace and schemas. A schema is
// `{ [SCHEMA]: json, optional }`, where json is its JSON Schema.

const SCHEMA = Symbol("schema");
const TYPE = Symbol("Type");
const BUILTIN = Symbol("builtin");

function schema(json, optional = false) {
  return { [SCHEMA]: json, optional };
}
const isSchema = (value) => Boolean(value && typeof value === "object" && SCHEMA in value);
const jsonOf = (value) => value[SCHEMA];

function builtin(name, fn) {
  return { [BUILTIN]: name, fn };
}

/** JSON Schema keywords an options object may carry (TypeBox passes them through). */
function options(value) {
  if (value === undefined) return {};
  if (!value || typeof value !== "object" || Array.isArray(value) || isSchema(value)) {
    throw new Error("schema options are not an object literal");
  }
  return value;
}

function literalType(value) {
  if (typeof value === "string") return "string";
  if (typeof value === "boolean") return "boolean";
  if (typeof value === "number") return "number";
  throw new Error(`Type.Literal of ${typeof value}`);
}

function needSchema(value, what) {
  if (!isSchema(value)) throw new Error(`${what} is not a schema`);
  return value;
}

/** The object schema behind a schema, following component references. */
function objectJson(reader, value) {
  let json = jsonOf(needSchema(value, "argument"));
  if (json.$ref) json = reader.components.get(json.$ref.split("/").pop());
  if (!json || json.type !== "object") throw new Error("not an object schema");
  return json;
}

function objectSchema(properties, required, extra = {}) {
  const json = { type: "object", properties, ...extra };
  const list = [...new Set(required)].sort();
  if (list.length) json.required = list;
  return schema(json);
}

const TYPE_BUILDERS = {
  String: (o) => schema({ type: "string", ...options(o) }),
  Integer: (o) => schema({ type: "integer", ...options(o) }),
  Number: (o) => schema({ type: "number", ...options(o) }),
  Boolean: (o) => schema({ type: "boolean", ...options(o) }),
  Null: (o) => schema({ type: "null", ...options(o) }),
  Unknown: (o) => schema({ ...options(o) }),
  Any: (o) => schema({ ...options(o) }),
  Literal: (value, o) => schema({ const: value, type: literalType(value), ...options(o) }),
  Union: (list, o) => {
    if (!Array.isArray(list)) throw new Error("Type.Union takes a list");
    return schema({ anyOf: list.map((item) => jsonOf(needSchema(item, "a union member"))), ...options(o) });
  },
  Array: (item, o) => schema({ type: "array", items: jsonOf(needSchema(item, "Type.Array's item")), ...options(o) }),
  Optional: (inner) => schema(jsonOf(needSchema(inner, "Type.Optional's argument")), true),
  Readonly: (inner) => needSchema(inner, "Type.Readonly's argument"),
  Object: (props, o) => {
    if (!props || typeof props !== "object" || Array.isArray(props) || isSchema(props)) {
      throw new Error("Type.Object takes an object literal");
    }
    const properties = {};
    const required = [];
    for (const [name, value] of Object.entries(props)) {
      properties[name] = jsonOf(needSchema(value, `property ${name}`));
      if (!value.optional) required.push(name);
    }
    return objectSchema(properties, required, options(o));
  },
  Record: (key, value, o) => {
    const json = { type: "object", additionalProperties: jsonOf(needSchema(value, "Type.Record's value")), ...options(o) };
    const keyJson = jsonOf(needSchema(key, "Type.Record's key"));
    if (keyJson.pattern || keyJson.format || keyJson.anyOf || keyJson.const !== undefined) json.propertyNames = keyJson;
    return schema(json);
  },
};

/** Builders that need the reader (component references): Partial, Pick, Omit, Composite. */
function shapeBuilders(reader) {
  const props = (value) => objectJson(reader, value);
  return {
    Partial: (value, o) => {
      const json = props(value);
      return objectSchema({ ...json.properties }, [], { ...rest(json), ...options(o) });
    },
    Pick: (value, names, o) => {
      const json = props(value);
      const keep = new Set(Array.isArray(names) ? names : [names]);
      const properties = Object.fromEntries(Object.entries(json.properties).filter(([k]) => keep.has(k)));
      return objectSchema(properties, (json.required ?? []).filter((k) => keep.has(k)), { ...rest(json), ...options(o) });
    },
    Omit: (value, names, o) => {
      const json = props(value);
      const drop = new Set(Array.isArray(names) ? names : [names]);
      const properties = Object.fromEntries(Object.entries(json.properties).filter(([k]) => !drop.has(k)));
      return objectSchema(properties, (json.required ?? []).filter((k) => !drop.has(k)), { ...rest(json), ...options(o) });
    },
    Composite: (list, o) => {
      if (!Array.isArray(list)) throw new Error("Type.Composite takes a list");
      const properties = {};
      const required = [];
      for (const item of list) {
        const json = props(item);
        Object.assign(properties, json.properties);
        required.push(...(json.required ?? []));
      }
      return objectSchema(properties, required, options(o));
    },
  };
}

/** An object schema's keywords other than its properties and required list. */
function rest(json) {
  const { type: _type, properties: _properties, required: _required, ...others } = json;
  return others;
}

// --- the reader ---------------------------------------------------------------------------------

class Reader {
  constructor(root) {
    this.root = root;
    /** Component name -> JSON Schema. */
    this.components = new Map();
    /** Component name -> the export it came from (`path#name`), to tell two exports apart. */
    this.componentSources = new Map();
    this.cache = new Map();
    this.sharedFiles = listFiles(root, SHARED, (p) => isSource(p) && !/\.test\.tsx?$/.test(p));
    this.sharedExports = null;
    this.builders = { ...TYPE_BUILDERS, ...shapeBuilders(this) };
  }

  /** Every top-level const and function of the shared package, by name (they are unique: the index
   * re-exports every module). */
  shared() {
    if (!this.sharedExports) {
      this.sharedExports = new Map();
      for (const path of this.sharedFiles) {
        for (const [name, node] of declarations(parse(this.root, path))) {
          if (!this.sharedExports.has(name)) this.sharedExports.set(name, { path, node });
        }
      }
    }
    return this.sharedExports;
  }

  /** What `name` means in the file at `path`: a declaration there, or what an import names. */
  binding(path, name) {
    const sf = parse(this.root, path);
    const local = declarations(sf).get(name);
    if (local) return { path, node: local };
    for (const statement of sf.statements) {
      if (!ts.isImportDeclaration(statement) || !statement.importClause?.namedBindings) continue;
      const bindings = statement.importClause.namedBindings;
      if (!ts.isNamedImports(bindings)) continue;
      const element = bindings.elements.find((e) => e.name.text === name);
      if (!element) continue;
      if (element.isTypeOnly || statement.importClause.isTypeOnly) return null;
      const imported = (element.propertyName ?? element.name).text;
      const spec = stringOf(statement.moduleSpecifier);
      if (spec === "@sinclair/typebox" || spec === "@workdock/shared") {
        if (imported === "Type") return { value: TYPE };
        if (spec === "@workdock/shared") return this.shared().get(imported) ?? null;
        return null;
      }
      if (spec && spec.startsWith(".")) {
        const target = posix.normalize(posix.join(posix.dirname(path), spec)).replace(/\.js$/, ".ts");
        if (!existsSync(join(this.root, target))) return null;
        return this.binding(target, imported);
      }
      return null;
    }
    if (path.startsWith(`${SHARED}/`)) return this.shared().get(name) ?? null;
    return null;
  }

  /** The value of a top-level declaration, evaluated once. */
  valueOf(found, name) {
    if ("value" in found) return found.value;
    const key = `${found.path}#${name}`;
    if (this.cache.has(key)) {
      const cached = this.cache.get(key);
      if (cached === IN_PROGRESS) throw new SpecError(found.path, lineOf(parse(this.root, found.path), found.node), `${name} refers to itself`);
      return cached;
    }
    this.cache.set(key, IN_PROGRESS);
    let value;
    if (ts.isFunctionDeclaration(found.node)) value = this.closure(found.node, found.path, new Map());
    else value = this.eval(found.node, found.path, new Map());
    if (isSchema(value) && found.path.startsWith(SCHEMA_FILES) && jsonOf(value).type === "object") {
      const doc = ts.isVariableDeclaration(found.node.parent) ? docOf(found.node.parent) : null;
      value = this.component(name, found.path, doc ? schema({ ...jsonOf(value), description: doc }, value.optional) : value);
    }
    this.cache.set(key, value);
    return value;
  }

  component(exportName, path, value) {
    let name = exportName.endsWith("Schema") && exportName.length > 6 ? exportName.slice(0, -6) : exportName;
    const source = `${path}#${exportName}`;
    if (this.componentSources.has(name) && this.componentSources.get(name) !== source) name = exportName;
    this.componentSources.set(name, source);
    this.components.set(name, jsonOf(value));
    return schema({ $ref: `#/components/schemas/${name}` }, value.optional);
  }

  closure(node, path, scope) {
    return { closure: node, path, scope };
  }

  fail(path, node, message) {
    throw new SpecError(path, lineOf(parse(this.root, path), node), message);
  }

  call(fn, args, path, node) {
    if (fn && fn[BUILTIN]) {
      try {
        return fn.fn(...args);
      } catch (error) {
        if (error instanceof SpecError) throw error;
        return this.fail(path, node, `${fn[BUILTIN]}: ${error.message}`);
      }
    }
    if (!fn || !fn.closure) return this.fail(path, node, `${node.expression.getText()} is not a function this reader evaluates`);
    const scope = new Map(fn.scope);
    fn.closure.parameters.forEach((parameter, i) => {
      if (!ts.isIdentifier(parameter.name)) this.fail(fn.path, parameter, "destructured parameters are not evaluated");
      let value = args[i];
      if (value === undefined && parameter.initializer) value = this.eval(parameter.initializer, fn.path, scope);
      scope.set(parameter.name.text, value);
    });
    const body = fn.closure.body;
    if (!body) return this.fail(fn.path, fn.closure, "a function without a body");
    if (!ts.isBlock(body)) return this.eval(body, fn.path, scope);
    const statements = body.statements;
    const last = statements[statements.length - 1];
    if (statements.length !== 1 || !ts.isReturnStatement(last) || !last.expression) {
      return this.fail(fn.path, body, "only functions whose body is one return statement are evaluated");
    }
    return this.eval(last.expression, fn.path, scope);
  }

  member(object, name, path, node) {
    if (object === TYPE) {
      const build = this.builders[name];
      if (!build) return this.fail(path, node, `Type.${name} is not evaluated`);
      return builtin(`Type.${name}`, build);
    }
    if (Array.isArray(object)) {
      if (name === "length") return object.length;
      if (name === "map" || name === "filter") {
        return builtin(`.${name}`, (fn) => {
          const run = (item, i) => this.call(fn, [item, i], path, node);
          return name === "map" ? object.map(run) : object.filter(run);
        });
      }
      return this.fail(path, node, `.${name} of a list is not evaluated`);
    }
    if (object && typeof object === "object" && !isSchema(object) && !object.closure && !object[BUILTIN]) {
      if (Object.prototype.hasOwnProperty.call(object, name)) return object[name];
      return undefined;
    }
    return this.fail(path, node, `.${name} is not evaluated here`);
  }

  eval(node, path, scope) {
    node = unwrap(node);
    if (!node) return undefined;
    if (ts.isIdentifier(node)) {
      const name = node.text;
      if (scope.has(name)) return scope.get(name);
      if (name === "undefined") return undefined;
      const found = this.binding(path, name);
      if (!found) return this.fail(path, node, `${name} cannot be resolved`);
      return this.valueOf(found, name);
    }
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return node.text;
    if (ts.isNumericLiteral(node)) return Number(node.text);
    if (node.kind === ts.SyntaxKind.TrueKeyword) return true;
    if (node.kind === ts.SyntaxKind.FalseKeyword) return false;
    if (node.kind === ts.SyntaxKind.NullKeyword) return null;
    if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.MinusToken) {
      const value = this.eval(node.operand, path, scope);
      if (typeof value !== "number") return this.fail(path, node, "minus of something other than a number");
      return -value;
    }
    if (ts.isTemplateExpression(node)) {
      let text = node.head.text;
      for (const span of node.templateSpans) text += String(this.eval(span.expression, path, scope)) + span.literal.text;
      return text;
    }
    if (ts.isArrayLiteralExpression(node)) {
      const out = [];
      for (const element of node.elements) {
        if (ts.isSpreadElement(element)) {
          const spread = this.eval(element.expression, path, scope);
          if (!Array.isArray(spread)) return this.fail(path, element, "spread of something other than a list");
          out.push(...spread);
        } else out.push(this.eval(element, path, scope));
      }
      return out;
    }
    if (ts.isObjectLiteralExpression(node)) {
      const out = {};
      for (const property of node.properties) {
        if (ts.isSpreadAssignment(property)) {
          const spread = this.eval(property.expression, path, scope);
          if (!spread || typeof spread !== "object" || Array.isArray(spread) || isSchema(spread)) {
            return this.fail(path, property, "spread of something other than an object");
          }
          Object.assign(out, spread);
          continue;
        }
        const key = propertyName(property.name);
        if (key === null) return this.fail(path, property, "a computed property name");
        if (ts.isPropertyAssignment(property)) out[key] = this.eval(property.initializer, path, scope);
        else if (ts.isShorthandPropertyAssignment(property)) out[key] = this.eval(property.name, path, scope);
        else return this.fail(path, property, "a method in an object literal");
        const doc = isSchema(out[key]) ? docOf(property) : null;
        if (doc) out[key] = schema({ ...jsonOf(out[key]), description: doc }, out[key].optional);
      }
      return out;
    }
    if (ts.isPropertyAccessExpression(node)) {
      return this.member(this.eval(node.expression, path, scope), node.name.text, path, node);
    }
    if (ts.isElementAccessExpression(node)) {
      const object = this.eval(node.expression, path, scope);
      const key = this.eval(node.argumentExpression, path, scope);
      if (Array.isArray(object) && typeof key === "number") return object[key];
      return this.member(object, String(key), path, node);
    }
    if (ts.isCallExpression(node)) {
      const fn = this.eval(node.expression, path, scope);
      const args = node.arguments.map((argument) => this.eval(argument, path, scope));
      return this.call(fn, args, path, node);
    }
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) return this.closure(node, path, scope);
    return this.fail(path, node, `${ts.SyntaxKind[node.kind]} is not evaluated`);
  }

  /** The JSON Schema of a schema expression, or an error at its place. */
  schemaAt(node, path) {
    const value = this.eval(node, path, new Map());
    if (!isSchema(value)) return this.fail(path, node, `${node.getText()} is not a schema`);
    return jsonOf(value);
  }

  /** A schema's JSON with component references followed (for its properties). */
  deref(json) {
    let seen = 0;
    while (json && json.$ref && seen++ < 20) json = this.components.get(json.$ref.split("/").pop());
    return json;
  }
}

const IN_PROGRESS = Symbol("in progress");

/** The text of a node's `/** ... *\/` comments, on one line; null when it has none. */
function docOf(node) {
  const parts = ts.getJSDocCommentsAndTags(node)
    .filter((doc) => ts.isJSDoc(doc))
    .map((doc) => ts.getTextOfJSDocComment(doc.comment) ?? "")
    .filter(Boolean);
  const text = parts.join(" ").replace(/\s+/g, " ").trim();
  return text || null;
}

function propertyName(name) {
  if (!name) return null;
  if (ts.isIdentifier(name) || ts.isStringLiteral(name) || ts.isNumericLiteral(name)) return name.text;
  return null;
}

/** Top-level consts and function declarations of a file, by name. */
function declarations(sf) {
  const out = new Map();
  for (const statement of sf.statements) {
    if (ts.isVariableStatement(statement)) {
      for (const d of statement.declarationList.declarations) {
        if (ts.isIdentifier(d.name) && d.initializer) out.set(d.name.text, d.initializer);
      }
    } else if (ts.isFunctionDeclaration(statement) && statement.name && statement.body) {
      out.set(statement.name.text, statement);
    }
  }
  return out;
}

// --- operations ---------------------------------------------------------------------------------

/** `/api/w/:ws/tasks/:taskId` -> `/api/w/{ws}/tasks/{taskId}`, and the parameter names. */
function openapiPath(path) {
  const names = [];
  const converted = path.replace(/:([A-Za-z_][A-Za-z0-9_]*)/g, (_, name) => {
    names.push(name);
    return `{${name}}`;
  });
  return { path: converted, names };
}

const STATUS_TEXT = { 200: "OK", 201: "Created", 202: "Accepted", 204: "No content" };

function security(isPublic) {
  return isPublic ? [] : [{ session: [] }, { token: [] }];
}

function parameters(reader, names, paramsJson, queryJson) {
  const out = [];
  const params = reader.deref(paramsJson);
  for (const name of names) {
    out.push({ in: "path", name, required: true, schema: params?.properties?.[name] ?? { type: "string" } });
  }
  const query = reader.deref(queryJson);
  if (query?.properties) {
    const required = new Set(query.required ?? []);
    for (const name of Object.keys(query.properties).sort()) {
      out.push({ in: "query", name, required: required.has(name), schema: query.properties[name] });
    }
  }
  return out;
}

function jsonContent(json) {
  return { "application/json": { schema: json } };
}

function errorResponses(operation, { isPublic, hasInput }) {
  const out = {};
  if (hasInput) out["400"] = { $ref: "#/components/responses/Invalid" };
  if (!isPublic) {
    out["401"] = { $ref: "#/components/responses/Unauthenticated" };
    out["403"] = { $ref: "#/components/responses/Forbidden" };
    out["404"] = { $ref: "#/components/responses/NotFound" };
  }
  Object.assign(operation.responses, out);
}

/** The core routes' operations. */
function routeOperations(reader, add) {
  for (const path of apiRouteFiles(reader.root)) {
    const sf = parse(reader.root, path);
    const tag = path.startsWith("packages/api/src/legacy/") ? "legacy" : posix.basename(path).replace(/\.tsx?$/, "");
    for (const route of routesIn(sf)) {
      if (!route.path.startsWith("/api/")) continue;
      const method = route.method.toLowerCase();
      if (!METHODS.includes(method)) continue;
      const schemaNode = route.options ? prop(route.options, "schema") : undefined;
      const config = route.options ? prop(route.options, "config") : undefined;
      const permission = config ? stringOf(prop(config, "permission")) : null;
      const publicNode = config ? prop(config, "public") : undefined;
      const isPublic = Boolean(publicNode && publicNode.kind === ts.SyntaxKind.TrueKeyword);
      const at = (name) => {
        const node = schemaNode ? prop(schemaNode, name) : undefined;
        return node ? reader.schemaAt(node, path) : null;
      };
      const { path: apiPath, names } = openapiPath(route.path);
      const body = at("body");
      const query = at("querystring");
      const params = at("params");
      const operation = { tags: [tag], security: security(isPublic), responses: {} };
      if (!isPublic) operation["x-permission"] = permission ?? "(none declared)";
      const list = parameters(reader, names, params, query);
      if (list.length) operation.parameters = list;
      if (body) operation.requestBody = { required: true, content: jsonContent(body) };
      const responseNode = schemaNode ? prop(schemaNode, "response") : undefined;
      const response = responseNode ? unwrap(responseNode) : undefined;
      if (response && ts.isObjectLiteralExpression(response)) {
        for (const property of response.properties) {
          const status = propertyName(property.name);
          if (status === null || !ts.isPropertyAssignment(property)) continue;
          const json = reader.schemaAt(property.initializer, path);
          operation.responses[status] = { description: STATUS_TEXT[status] ?? "Answer", content: jsonContent(json) };
        }
      }
      if (Object.keys(operation.responses).length === 0) {
        operation.responses.default = { description: "Not described by a schema" };
      }
      errorResponses(operation, { isPublic, hasInput: Boolean(body || query || params) });
      add(apiPath, method, operation, `${path}:${route.line}`);
    }
  }
}

/** `ext.command("<id>", { args, result }, ...)` calls in an extension's files, by command id. */
function commandSchemas(reader, dir) {
  const out = new Map();
  for (const path of listFiles(reader.root, `extensions/${dir}`, isSource)) {
    const sf = parse(reader.root, path);
    ts.forEachChild(sf, function visit(node) {
      if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
          node.expression.name.text === "command" && node.arguments.length >= 2) {
        const id = stringOf(node.arguments[0]);
        const schemas = unwrap(node.arguments[1]);
        if (id !== null && schemas && ts.isObjectLiteralExpression(schemas)) {
          out.set(id, { path, args: prop(schemas, "args"), result: prop(schemas, "result") });
        }
      }
      ts.forEachChild(node, visit);
    });
  }
  return out;
}

/** The extensions' commands and manifest routes. */
function extensionOperations(reader, add) {
  for (const { dir, path: manifestPath, manifest } of readManifests(reader.root)) {
    if (!manifest || typeof manifest.id !== "string") continue;
    const handlers = commandSchemas(reader, dir);
    for (const command of Array.isArray(manifest.commands) ? manifest.commands : []) {
      if (!command || typeof command.id !== "string" || command.runs === "client") continue;
      const found = handlers.get(command.id);
      const args = found?.args ? reader.schemaAt(found.args, found.path) : {};
      const result = found?.result ? reader.schemaAt(found.result, found.path) : null;
      const operation = {
        tags: [manifest.id],
        summary: typeof command.title === "string" ? command.title : command.id,
        security: security(false),
        "x-permission": typeof command.permission === "string" ? command.permission : "(none declared)",
        "x-extension": manifest.id,
        "x-activity": command.activity ?? "(none declared)",
        parameters: [{ in: "path", name: "ws", required: true, schema: { type: "string" } }],
        requestBody: {
          required: true,
          content: jsonContent({ type: "object", properties: { args }, required: ["args"], additionalProperties: false }),
        },
        responses: result
          ? { 200: { description: "The command's result", content: jsonContent(result) } }
          : { default: { description: "Not described by a schema" } },
      };
      errorResponses(operation, { isPublic: false, hasInput: true });
      operation.responses["409"] = { $ref: "#/components/responses/Conflict" };
      add(`/api/w/{ws}/cmd/${command.id}`, "post", operation, `${manifestPath}#${command.id}`);
    }
    (Array.isArray(manifest.routes) ? manifest.routes : []).forEach((route, i) => {
      if (!route || typeof route.path !== "string" || typeof route.method !== "string") return;
      const method = route.method.toLowerCase();
      if (!METHODS.includes(method)) return;
      const { path: apiPath, names } = openapiPath(route.path);
      const operation = {
        tags: [manifest.id],
        security: security(false),
        "x-permission": typeof route.permission === "string" ? route.permission : "(none declared)",
        "x-extension": manifest.id,
        parameters: names.map((name) => ({ in: "path", name, required: true, schema: { type: "string" } })),
        responses: { default: { description: "Answered by the extension; not described by a schema" } },
      };
      errorResponses(operation, { isPublic: false, hasInput: false });
      add(apiPath, method, operation, `${manifestPath}#routes[${i}]`);
    });
  }
}

/** Keys sorted at every level (lists keep their order). */
function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, sorted(value[key])]));
  }
  return value;
}

/** The spec as an object; throws SpecError for a schema it cannot evaluate, Error for a clash. */
export function buildSpec(root) {
  const reader = new Reader(root);
  const paths = {};
  const origins = new Map();
  const add = (path, method, operation, origin) => {
    const key = `${method.toUpperCase()} ${path}`;
    if (origins.has(key)) throw new Error(`${key} is declared twice: ${origins.get(key)} and ${origin}`);
    origins.set(key, origin);
    (paths[path] ??= {})[method] = operation;
  };
  routeOperations(reader, add);
  extensionOperations(reader, add);
  const errorBody = reader.binding(`${SHARED}/schemas/common.ts`, "ErrorBody");
  const error = errorBody ? jsonOf(reader.valueOf(errorBody, "ErrorBody")) : { type: "object" };
  const response = (description) => ({ description, content: jsonContent(error) });
  const spec = {
    openapi: "3.1.0",
    info: {
      title: "Workdock API",
      version: "1",
      description: "Generated by `bin/dockctl openapi` from the routes, the extension manifests and the shared " +
        "schemas (docs/adr/0010-public-api.md). Do not edit by hand. Guide: docs/api/guide.md.",
    },
    paths,
    components: {
      schemas: Object.fromEntries(reader.components),
      responses: {
        Invalid: response("400 invalid: the request does not match its schema"),
        Unauthenticated: response("401 unauthenticated: no session, or no valid token for this workspace"),
        Forbidden: response("403 forbidden (the role or the token's scopes do not allow it) or extension_disabled"),
        NotFound: response("404 not_found: no such workspace for you, or no such thing in it"),
        Conflict: response("409: a house conflict (already_archived, has_open_tasks, rolled_back, ...)"),
      },
      securitySchemes: {
        session: { type: "apiKey", in: "cookie", name: "wd_session", description: "The app's session (POST /api/session)" },
        token: {
          type: "http",
          scheme: "bearer",
          bearerFormat: "wdp_",
          description: "An API token of the workspace in the path; its scopes must hold the operation's x-permission",
        },
      },
    },
  };
  return sorted(spec);
}

function operations(spec) {
  const out = new Map();
  for (const [path, item] of Object.entries(spec?.paths ?? {})) {
    for (const [method, operation] of Object.entries(item ?? {})) out.set(`${method.toUpperCase()} ${path}`, operation);
  }
  return out;
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** What differs between a committed spec and a generated one, one line each, sorted. */
export function differences(committed, generated) {
  const out = [];
  const before = operations(committed);
  const after = operations(generated);
  for (const [key, operation] of after) {
    if (!before.has(key)) out.push(`${key} is served but not in the spec`);
    else if (!same(before.get(key), operation)) out.push(`${key} differs from the route or its schemas`);
  }
  for (const key of before.keys()) if (!after.has(key)) out.push(`${key} is in the spec but no longer served`);
  const oldSchemas = committed?.components?.schemas ?? {};
  const newSchemas = generated?.components?.schemas ?? {};
  for (const [name, json] of Object.entries(newSchemas)) {
    if (!(name in oldSchemas)) out.push(`schema ${name} is missing`);
    else if (!same(oldSchemas[name], json)) out.push(`schema ${name} differs from packages/shared/src/schemas`);
  }
  for (const name of Object.keys(oldSchemas)) if (!(name in newSchemas)) out.push(`schema ${name} is no longer used`);
  return out.sort();
}

export function renderSpec(root) {
  return JSON.stringify(buildSpec(root), null, 2) + "\n";
}

export function openapiCommand(root, args) {
  const check = args.includes("--check");
  const unknown = args.filter((a) => a !== "--check");
  if (unknown.length) throw new Error(`openapi: unknown argument ${unknown[0]} (usage: dockctl openapi [--check])`);
  const text = renderSpec(root);
  const target = join(root, SPEC);
  const current = existsSync(target) ? readFileSync(target, "utf8") : null;
  const spec = JSON.parse(text);
  const operations = Object.values(spec.paths).reduce((n, item) => n + Object.keys(item).length, 0);
  const schemas = Object.keys(spec.components.schemas).length;
  if (check) {
    if (current === text) {
      console.log(`openapi: ${SPEC} is up to date (${operations} operations, ${schemas} schemas)`);
      return 0;
    }
    console.log(`openapi: ${SPEC} is ${current === null ? "missing" : "out of date"}; run bin/dockctl openapi`);
    if (current !== null) {
      let committed = null;
      try {
        committed = JSON.parse(current);
      } catch {
        console.log("  (the committed file is not valid JSON)");
      }
      if (committed) for (const line of differences(committed, spec)) console.log(`  ${line}`);
    }
    return 1;
  }
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, text);
  console.log(`openapi: ${current === text ? "unchanged" : "wrote"} ${SPEC} (${operations} operations, ${schemas} schemas)`);
  return 0;
}
