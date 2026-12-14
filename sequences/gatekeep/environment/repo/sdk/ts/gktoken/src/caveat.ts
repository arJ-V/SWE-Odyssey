/**
 * Caveats: what a child narrows (ADR 0002, "Children"): any of `scopes`, `expires_in` (whole
 * seconds), `prefix` (a canonical path, by whole segments) and `label` (who the child is for). What
 * a caveat leaves out the child keeps from its parent: `toRequest` writes the parent's scopes and
 * prefix into the request, because the child endpoint takes a full request and would otherwise
 * mint a child without them. The field names and checks are the Python SDK's.
 */
import { CaveatInvalid } from "./errors";
import type { TokenInfo } from "./token";

export interface Caveat {
  scopes?: string[];
  expires_in?: number;
  prefix?: string;
  label?: string;
}

export const FIELDS = ["scopes", "expires_in", "prefix", "label"] as const;
export const LABEL_MAX = 64;

/** The body of `POST /v1/tokens/child`. */
export interface ChildRequest {
  scopes: string[];
  expires_in_s?: number;
  path_prefix?: string;
  label?: string;
}

export function checkPrefix(prefix: unknown): string {
  if (typeof prefix !== "string" || !prefix.startsWith("/")) throw new CaveatInvalid("prefix is not an absolute path");
  if (/[%?#]/.test(prefix)) throw new CaveatInvalid("prefix is not a canonical path (no percent-encoding, query or fragment)");
  if (prefix !== "/") {
    for (const seg of prefix.slice(1).split("/")) {
      if (seg === "" || seg === "." || seg === "..") throw new CaveatInvalid("prefix is not a canonical path (empty or dot segment)");
    }
  }
  return prefix;
}

export function checkLabel(label: unknown): string {
  if (typeof label !== "string" || label === "") throw new CaveatInvalid("label is not a non-empty string");
  if (label.length > LABEL_MAX) throw new CaveatInvalid(`label is longer than ${LABEL_MAX} characters`);
  for (const ch of label) {
    const c = ch.codePointAt(0) ?? 0;
    if (c < 0x21 || c > 0x7e) throw new CaveatInvalid("label has a space or a character that is not printable ASCII");
  }
  return label;
}

/** A checked copy of `value`, which must be an object with only the caveat's fields. */
export function caveatOf(value: unknown): Caveat {
  if (value === null || typeof value !== "object" || Array.isArray(value)) throw new CaveatInvalid("a caveat is an object");
  const v = value as Record<string, unknown>;
  const unknown = Object.keys(v).filter((k) => !(FIELDS as readonly string[]).includes(k)).sort();
  if (unknown.length > 0) throw new CaveatInvalid(`unknown caveat field(s) ${unknown.join(", ")}; a caveat has ${FIELDS.join(", ")}`);
  const out: Caveat = {};
  if (v.scopes !== undefined) {
    if (!Array.isArray(v.scopes) || !v.scopes.every((s) => typeof s === "string" && s !== "")) throw new CaveatInvalid("scopes is not a list of scope names");
    out.scopes = [...(v.scopes as string[])];
  }
  if (v.expires_in !== undefined) {
    if (typeof v.expires_in !== "number" || !Number.isInteger(v.expires_in)) throw new CaveatInvalid("expires_in is not whole seconds");
    if (v.expires_in <= 0) throw new CaveatInvalid("expires_in is not positive");
    out.expires_in = v.expires_in;
  }
  if (v.prefix !== undefined) out.prefix = checkPrefix(v.prefix);
  if (v.label !== undefined) out.label = checkLabel(v.label);
  return out;
}

/** The request for a child of `parent` narrowed by `caveat`. */
export function toRequest(caveat: Caveat, parent: TokenInfo): ChildRequest {
  const c = caveatOf(caveat);
  const body: ChildRequest = { scopes: c.scopes ?? [...parent.scopes] };
  if (c.expires_in !== undefined) body.expires_in_s = c.expires_in;
  const prefix = c.prefix ?? parent.prefix;
  if (prefix !== null && prefix !== undefined) body.path_prefix = prefix;
  if (c.label !== undefined) body.label = c.label;
  return body;
}
