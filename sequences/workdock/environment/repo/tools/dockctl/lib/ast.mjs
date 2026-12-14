// Reading TypeScript sources as data, with the compiler API: nothing here imports or runs the
// files it reads.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";

export { ts };

const parsed = new Map();

/** The source file at `rel` (a path relative to `root`, with forward slashes). */
export function parse(root, rel) {
  const key = join(root, rel);
  if (!parsed.has(key)) {
    const text = readFileSync(key, "utf8");
    const kind = rel.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
    parsed.set(key, ts.createSourceFile(rel, text, ts.ScriptTarget.Latest, true, kind));
  }
  return parsed.get(key);
}

const SKIP = new Set(["node_modules", "dist", ".git", ".vite"]);

/** Files under `dir` (relative to root) whose name passes `test`, recursively, sorted. */
export function listFiles(root, dir, test = () => true) {
  dir = dir.replace(/\/+$/, "");
  const out = [];
  const start = join(root, dir);
  if (!existsSync(start)) return out;
  const visit = (rel) => {
    for (const name of readdirSync(join(root, rel)).sort()) {
      if (SKIP.has(name) || name.startsWith(".")) continue;
      const child = `${rel}/${name}`;
      if (statSync(join(root, child)).isDirectory()) visit(child);
      else if (test(child)) out.push(child);
    }
  };
  visit(dir);
  return out;
}

export const isSource = (path) => /\.(ts|tsx)$/.test(path) && !path.endsWith(".d.ts");

export function walk(node, visit) {
  visit(node);
  ts.forEachChild(node, (child) => walk(child, visit));
}

export function lineOf(sf, node) {
  return sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
}

/** The text of a string literal or a template without substitutions; null otherwise. */
export function stringOf(node) {
  if (node && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node))) return node.text;
  return null;
}

/** `a.b.c` for an identifier or a chain of property accesses; null for anything else. */
export function nameOf(node) {
  if (!node) return null;
  if (ts.isIdentifier(node)) return node.text;
  if (ts.isPropertyAccessExpression(node)) {
    const left = nameOf(node.expression);
    return left === null ? null : `${left}.${node.name.text}`;
  }
  return null;
}

export function calls(sf) {
  const out = [];
  walk(sf, (node) => {
    if (ts.isCallExpression(node)) out.push(node);
  });
  return out;
}

/** Strips `x as const`, `x satisfies T` and parentheses. */
export function unwrap(node) {
  while (node && (ts.isAsExpression(node) || ts.isSatisfiesExpression?.(node) || ts.isParenthesizedExpression(node))) {
    node = node.expression;
  }
  return node;
}

/** The value of property `name` of an object literal, or undefined. */
export function prop(object, name) {
  object = unwrap(object);
  if (!object || !ts.isObjectLiteralExpression(object)) return undefined;
  for (const property of object.properties) {
    const key = property.name && (ts.isIdentifier(property.name) || ts.isStringLiteral(property.name) || ts.isNumericLiteral(property.name))
      ? property.name.text
      : null;
    if (key !== name) continue;
    if (ts.isPropertyAssignment(property)) return property.initializer;
    if (ts.isShorthandPropertyAssignment(property)) return property.name;
  }
  return undefined;
}

export function propNames(object) {
  object = unwrap(object);
  if (!object || !ts.isObjectLiteralExpression(object)) return [];
  return object.properties
    .filter((p) => p.name && (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name) || ts.isNumericLiteral(p.name)))
    .map((p) => p.name.text);
}

/** The initializer of a top-level `const name = ...` (exported or not). */
export function topLevelConst(sf, name) {
  for (const statement of sf.statements) {
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      if (ts.isIdentifier(declaration.name) && declaration.name.text === name) return declaration.initializer;
    }
  }
  return undefined;
}

export function topLevelConsts(sf) {
  const out = new Map();
  for (const statement of sf.statements) {
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      if (ts.isIdentifier(declaration.name) && declaration.initializer) out.set(declaration.name.text, declaration.initializer);
    }
  }
  return out;
}

/** Import (and re-export) specifiers of a file, with their lines; dynamic imports included. */
export function importsOf(sf) {
  const out = [];
  walk(sf, (node) => {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
      out.push({ spec: stringOf(node.moduleSpecifier), line: lineOf(sf, node), node });
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      out.push({ spec: stringOf(node.arguments[0]) ?? "(computed)", line: lineOf(sf, node), node });
    }
  });
  return out;
}

/** The name of the function (or method, or variable holding a function) around a node. */
export function enclosingFunction(node) {
  for (let at = node.parent; at; at = at.parent) {
    if ((ts.isFunctionDeclaration(at) || ts.isMethodDeclaration(at)) && at.name) return at.name.getText();
    if ((ts.isArrowFunction(at) || ts.isFunctionExpression(at)) && ts.isVariableDeclaration(at.parent)) {
      return at.parent.name.getText();
    }
  }
  return null;
}

/** String keys of an object literal or elements of an array literal held by a top-level const. */
export function constKeys(root, rel, name) {
  if (!existsSync(join(root, rel))) return [];
  const value = unwrap(topLevelConst(parse(root, rel), name));
  if (!value) return [];
  if (ts.isObjectLiteralExpression(value)) return propNames(value);
  if (ts.isArrayLiteralExpression(value)) return value.elements.map(stringOf).filter((s) => s !== null);
  return [];
}

export function readJson(root, rel) {
  return JSON.parse(readFileSync(join(root, rel), "utf8"));
}
