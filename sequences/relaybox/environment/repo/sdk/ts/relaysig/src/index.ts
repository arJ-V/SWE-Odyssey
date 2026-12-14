// Verify relaybox webhook signatures (docs/signing.md of the relaybox repository).
//
//   import { verify, SignatureError } from "@relaybox/relaysig";
//   verify(request.headers, rawBody, [secret]);
//
// A request carries X-Relay-Signature: t=<unix seconds>,v1=<hex>[,v1=<hex>...]. Each v1 is the hex
// HMAC-SHA256, under one of the endpoint's secrets, of canonical string v1:
//
//   v1\n<X-Relay-Delivery>\n<t>\n<signed header lines>\n\n<hex sha256 of the body>
//
// The signed header lines are "<lower-cased name>:<trimmed value>", one for each name listed in
// X-Relay-Signed-Headers (comma-separated), sorted, joined with "\n"; none when it is absent. A
// request passes when any v1 matches any of the secrets (there are two during a secret rotation)
// and t is within TOLERANCE seconds of the receiver's clock.

import { createHash, createHmac, timingSafeEqual } from "node:crypto";

/** How far t may be from the receiver's clock, in seconds. */
export const TOLERANCE = 300;

export const HEADER_SIGNATURE = "x-relay-signature";
export const HEADER_SIGNED_HEADERS = "x-relay-signed-headers";
export const HEADER_DELIVERY = "x-relay-delivery";

/** Why a request did not verify. */
export type Reason = "no-signature" | "malformed" | "expired" | "mismatch";

export class SignatureError extends Error {
  readonly reason: Reason;
  constructor(reason: Reason, message: string) {
    super(`relaysig: ${message}`);
    this.name = "SignatureError";
    this.reason = reason;
  }
}

/** Headers as a plain object (Node's IncomingHttpHeaders), a Headers object, or name/value pairs. */
export type HeaderInput =
  | Record<string, string | string[] | undefined>
  | { forEach(cb: (value: string, name: string) => void): void }
  | Iterable<[string, string]>;

/** Every header by lower-cased name, all values kept. */
export function lowerHeaders(input: HeaderInput): Map<string, string[]> {
  const out = new Map<string, string[]>();
  const add = (name: string, value: string | string[] | undefined) => {
    if (value === undefined) return;
    const key = name.toLowerCase();
    const list = out.get(key) ?? [];
    if (Array.isArray(value)) list.push(...value.map(String));
    else list.push(String(value));
    out.set(key, list);
  };
  if (typeof (input as { forEach?: unknown }).forEach === "function" && !Array.isArray(input)) {
    (input as { forEach(cb: (value: string, name: string) => void): void }).forEach((value, name) => add(name, value));
  } else if (Symbol.iterator in Object(input)) {
    for (const [name, value] of input as Iterable<[string, string]>) add(name, value);
  } else {
    for (const [name, value] of Object.entries(input as Record<string, string | string[] | undefined>)) add(name, value);
  }
  return out;
}

const RESERVED = new Set(["host", "content-type", "content-length", "user-agent"]);

/** Whether a header name is reserved by the signing spec (it is never a signed custom header). */
export function reserved(name: string): boolean {
  const n = name.trim().toLowerCase();
  return RESERVED.has(n) || n.startsWith("x-relay-");
}

/** Canonical string v1 of a request. */
export function canonical(deliveryId: string, t: number, headerLines: readonly string[], body: Uint8Array | string): string {
  const digest = createHash("sha256").update(body).digest("hex");
  return `v1\n${deliveryId}\n${t}\n${headerLines.join("\n")}\n\n${digest}`;
}

/** The hex HMAC-SHA256 of a canonical string under one secret (what relaybox sends). */
export function sign(secret: string, canonicalString: string): string {
  return createHmac("sha256", secret).update(canonicalString).digest("hex");
}

/** The lines of the headers X-Relay-Signed-Headers lists, sorted. */
export function signedHeaderLines(input: HeaderInput): string[] {
  const headers = lowerHeaders(input);
  const listed = (headers.get(HEADER_SIGNED_HEADERS) ?? []).join(",");
  if (listed.trim() === "") return [];
  const lines: string[] = [];
  for (const raw of listed.split(",")) {
    const name = raw.trim().toLowerCase();
    if (name === "") continue;
    const values = headers.get(name);
    if (!values || values.length === 0) throw new SignatureError("malformed", `signed header ${name} is missing`);
    lines.push(`${name}:${values.join(",").trim()}`);
  }
  return lines.sort();
}

/** t and the v1 values of an X-Relay-Signature header. */
export function parseSignature(value: string): { t: number; signatures: string[] } {
  let t: number | undefined;
  const signatures: string[] = [];
  for (const part of value.split(",")) {
    const trimmed = part.trim();
    const eq = trimmed.indexOf("=");
    if (eq < 0) throw new SignatureError("malformed", `signature part "${trimmed}" is not key=value`);
    const key = trimmed.slice(0, eq);
    const val = trimmed.slice(eq + 1);
    if (key === "t") {
      if (t !== undefined) throw new SignatureError("malformed", "two timestamps");
      if (!/^\d+$/.test(val)) throw new SignatureError("malformed", `timestamp "${val}" is not a number`);
      t = Number(val);
    } else if (key === "v1") {
      signatures.push(val);
    }
  }
  if (t === undefined) throw new SignatureError("malformed", "no timestamp");
  if (signatures.length === 0) throw new SignatureError("malformed", "no v1 signature");
  return { t, signatures };
}

export interface VerifyOptions {
  /** Unix seconds to verify as of (default: now). */
  now?: number;
  /** Seconds t may differ from now (default TOLERANCE). */
  tolerance?: number;
}

/** Verify a request; throws a SignatureError when it does not pass. */
export function verify(input: HeaderInput, body: Uint8Array | string, secrets: readonly string[], opts: VerifyOptions = {}): void {
  if (secrets.length === 0) throw new TypeError("relaysig: no secrets to verify with");
  const headers = lowerHeaders(input);
  const sig = headers.get(HEADER_SIGNATURE)?.[0];
  if (!sig) throw new SignatureError("no-signature", "no X-Relay-Signature");
  const { t, signatures } = parseSignature(sig);
  const now = opts.now ?? Date.now() / 1000;
  const tolerance = opts.tolerance ?? TOLERANCE;
  if (Math.abs(now - t) > tolerance) throw new SignatureError("expired", `timestamp ${t} is ${Math.round(now - t)}s from now`);
  const delivery = headers.get(HEADER_DELIVERY)?.[0];
  if (!delivery) throw new SignatureError("malformed", "no X-Relay-Delivery");
  const string = canonical(delivery, t, signedHeaderLines(input), body);
  for (const secret of secrets) {
    const want = Buffer.from(sign(secret, string), "hex");
    for (const got of signatures) {
      const gotBuf = Buffer.from(got.toLowerCase(), "hex");
      if (gotBuf.length === want.length && timingSafeEqual(gotBuf, want)) return;
    }
  }
  throw new SignatureError("mismatch", "no signature matches");
}

/** isValid is verify as a boolean. */
export function isValid(input: HeaderInput, body: Uint8Array | string, secrets: readonly string[], opts: VerifyOptions = {}): boolean {
  try {
    verify(input, body, secrets, opts);
    return true;
  } catch (e) {
    if (e instanceof SignatureError) return false;
    throw e;
  }
}
