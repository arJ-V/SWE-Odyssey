/**
 * Reading a token without its key (ADR 0002, "Credentials and principals").
 *
 * A root token is `gk1.<claims>.<sig>`: the claims are base64url (no padding) of a JSON object
 * with `jti`, `ten`, `sub`, `scp` and `exp`, and optionally `pfx` (a path prefix the token is
 * limited to) and `par` (the parent of a child minted by the child endpoint). The signature is
 * HMAC-SHA256 under the tenant's key, which only the gateway holds: `inspect` reads what a token
 * claims and cannot tell whether the gateway will accept it.
 */
import { decode } from "./base64url";
import { TokenInvalid } from "./errors";

export const PREFIX = "gk1";
export const API_KEY_PREFIX = "gkk_";

export interface TokenInfo {
  /** `root`, or `child` for a token the child endpoint minted (it names its `parent`). */
  readonly kind: "root" | "child";
  readonly tenant: string;
  readonly jti: string;
  readonly sub: string;
  readonly scopes: readonly string[];
  /** Expiry, Unix seconds (the gateway's business time). */
  readonly exp: number;
  readonly prefix: string | null;
  readonly parent: string | null;
  /** The raw signature. */
  readonly signature: Uint8Array;
}

function str(claims: Record<string, unknown>, key: string): string {
  const v = claims[key];
  if (typeof v !== "string") throw new TokenInvalid(`claim ${key} is ${v === undefined ? "missing" : "not a string"}`);
  return v;
}

function optStr(claims: Record<string, unknown>, key: string): string | null {
  return claims[key] === undefined || claims[key] === null ? null : str(claims, key);
}

/**
 * Read a token's claims. Throws `TokenInvalid` for anything that is not a well-formed root-format
 * token; a well-formed token with a wrong signature inspects fine.
 */
export function inspect(token: string): TokenInfo {
  if (typeof token !== "string") throw new TokenInvalid("a token is a string");
  token = token.trim();
  if (token.startsWith(API_KEY_PREFIX)) throw new TokenInvalid("this is an API key, not a token; API keys carry no claims");
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== PREFIX) throw new TokenInvalid(`not a ${PREFIX}.<claims>.<signature> token`);
  let raw: Uint8Array;
  let signature: Uint8Array;
  try {
    raw = decode(parts[1]);
    signature = decode(parts[2]);
  } catch (e) {
    throw new TokenInvalid(`not a token: ${(e as Error).message}`);
  }
  let claims: unknown;
  try {
    claims = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  } catch {
    throw new TokenInvalid("the claims are not JSON");
  }
  if (claims === null || typeof claims !== "object" || Array.isArray(claims)) throw new TokenInvalid("the claims are not a JSON object");
  const c = claims as Record<string, unknown>;
  const scp = c["scp"];
  if (!Array.isArray(scp) || !scp.every((s) => typeof s === "string")) throw new TokenInvalid("claim scp is not a list of scopes");
  const exp = c["exp"];
  if (typeof exp !== "number" || !Number.isInteger(exp)) throw new TokenInvalid("claim exp is not Unix seconds");
  const parent = optStr(c, "par");
  return {
    kind: parent === null ? "root" : "child",
    tenant: str(c, "ten"),
    jti: str(c, "jti"),
    sub: str(c, "sub"),
    scopes: scp as string[],
    exp,
    prefix: optStr(c, "pfx"),
    parent,
    signature,
  };
}

/** Whether `exp` has passed at `now` (Unix seconds; default: this machine's clock). */
export function expired(info: TokenInfo, now: number = Date.now() / 1000): boolean {
  return info.exp <= now;
}

/** The inspection as plain data, as the vectors and the Python SDK's `as_dict` show it. */
export function asPlain(info: TokenInfo): Record<string, unknown> {
  return {
    kind: info.kind,
    tenant: info.tenant,
    jti: info.jti,
    sub: info.sub,
    scopes: [...info.scopes],
    exp: info.exp,
    prefix: info.prefix,
    parent: info.parent,
  };
}

export function isToken(value: string): boolean {
  try {
    inspect(value);
    return true;
  } catch {
    return false;
  }
}
