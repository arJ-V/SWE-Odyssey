/**
 * The shared vectors (sdk/vectors/, ADR 0015) against this SDK. The caller reads the three files
 * (this module does no I/O, so it runs anywhere the SDK does); the Python SDK and the gateway's
 * tests check the same files.
 */
import { toHex } from "./base64url";
import { toRequest } from "./caveat";
import { GkTokenError } from "./errors";
import { asPlain, inspect } from "./token";

/* eslint-disable @typescript-eslint/no-explicit-any */
export interface VectorFiles {
  tokens: any;
  malformed: any;
  children: any;
}

export const NOT_A_TOKEN = "not-a-token";

function errorOf(fn: () => unknown): string | null {
  try {
    fn();
  } catch (e) {
    if (e instanceof GkTokenError) return e.code;
    throw e;
  }
  return null;
}

/** JSON equality for plain data (key order ignored). */
export function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => same(x, b[i]));
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a as object).filter((k) => (a as any)[k] !== undefined).sort();
    const kb = Object.keys(b as object).filter((k) => (b as any)[k] !== undefined).sort();
    return same(ka, kb) && ka.every((k) => same((a as any)[k], (b as any)[k]));
  }
  return false;
}

/** Every way this SDK disagrees with the vectors (empty: none). */
export function checkVectors(v: VectorFiles): string[] {
  const failures: string[] = [];
  const byName = new Map<string, string>();
  for (const t of v.tokens.tokens) {
    byName.set(t.name, t.token);
    let info;
    try {
      info = inspect(t.token);
    } catch (e) {
      failures.push(`roots.json ${t.name}: inspect threw ${(e as GkTokenError).code}: ${(e as Error).message}`);
      continue;
    }
    if (!same(asPlain(info), t.inspect)) failures.push(`roots.json ${t.name}: inspect gave ${JSON.stringify(asPlain(info))}, the vector says ${JSON.stringify(t.inspect)}`);
    if (toHex(info.signature) !== t.signature_hex) failures.push(`roots.json ${t.name}: the signature bytes differ`);
  }
  for (const c of v.malformed.cases) {
    const got = errorOf(() => inspect(c.token));
    if (got !== c.inspect_error) failures.push(`malformed.json ${c.name}: inspect gave ${got ?? "no error"}, the vector says ${c.inspect_error ?? "no error"}`);
  }
  for (const c of v.children.children) {
    let got;
    try {
      got = toRequest(c.caveat, inspect(byName.get(c.parent) ?? NOT_A_TOKEN));
    } catch (e) {
      failures.push(`children.json ${c.name}: threw ${(e as GkTokenError).code}: ${(e as Error).message}`);
      continue;
    }
    if (!same(got, c.request)) failures.push(`children.json ${c.name}: request ${JSON.stringify(got)}, the vector says ${JSON.stringify(c.request)}`);
  }
  for (const c of v.children.refused) {
    const parent = c.parent === null ? NOT_A_TOKEN : byName.get(c.parent) ?? NOT_A_TOKEN;
    const got = errorOf(() => toRequest(c.caveat, inspect(parent)));
    if (got !== c.error) failures.push(`children.json refused ${c.name}: ${got ?? "no error"}, the vector says ${c.error}`);
  }
  return failures;
}
