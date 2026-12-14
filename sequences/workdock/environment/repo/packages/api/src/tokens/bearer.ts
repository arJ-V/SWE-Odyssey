// Bearers of API tokens (docs/adr/0009-api-tokens.md): `wdp_` and 40 characters of base64url, 240
// random bits. The database keeps the sha256 of the whole bearer (`api_tokens.token_hash`) and its
// first twelve characters (`prefix`, `wdp_` and eight more), which the Tokens page shows so people
// can tell their tokens apart; the bearer itself is answered once, when the token is made.
import { createHash, randomBytes } from "node:crypto";

export const BEARER_PREFIX = "wdp_";
const BEARER = /^wdp_[A-Za-z0-9_-]{40}$/;
const PREFIX_LENGTH = 12;

export interface NewBearer {
  bearer: string;
  hash: string;
  prefix: string;
}

export function hashOf(bearer: string): string {
  return createHash("sha256").update(bearer).digest("hex");
}

export function prefixOf(bearer: string): string {
  return bearer.slice(0, PREFIX_LENGTH);
}

export function isBearer(value: string): boolean {
  return BEARER.test(value);
}

/** A fresh bearer with the hash and prefix the database keeps. */
export function newBearer(): NewBearer {
  const bearer = BEARER_PREFIX + randomBytes(30).toString("base64url");
  return { bearer, hash: hashOf(bearer), prefix: prefixOf(bearer) };
}

/**
 * The credential of an `Authorization` header that names a Workdock token: the text after
 * `Bearer ` (any case) when it starts with `wdp_`; null for no header, another scheme, or another
 * kind of bearer, which are not ours to judge.
 */
export function bearerOf(header: string | string[] | undefined): string | null {
  const value = Array.isArray(header) ? header[0] : header;
  if (!value) return null;
  const match = /^bearer\s+(\S+)\s*$/i.exec(value);
  if (!match || !match[1].startsWith(BEARER_PREFIX)) return null;
  return match[1];
}
