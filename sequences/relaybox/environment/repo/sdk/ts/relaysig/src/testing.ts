// Sign requests the way relaybox does, for receivers' own tests:
//
//   import { signedHeaders } from "@relaybox/relaysig/testing";
//   const headers = signedHeaders(body, ["whsec_test"]);
import { randomUUID } from "node:crypto";
import { canonical, sign } from "./index.ts";

export interface SignOptions {
  deliveryId?: string;
  t?: number;
  signed?: Record<string, string>;
  eventType?: string;
  attempt?: number;
}

/** The headers of a signed request, one v1 per secret. */
export function signedHeaders(body: string | Uint8Array, secrets: readonly string[], opts: SignOptions = {}): Record<string, string> {
  if (secrets.length === 0) throw new TypeError("relaysig: at least one secret");
  const deliveryId = opts.deliveryId ?? `dlv_test_${randomUUID().replaceAll("-", "").slice(0, 16)}`;
  const t = opts.t ?? Math.floor(Date.now() / 1000);
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "User-Agent": "relaybox-webhooks/1.0",
    "X-Relay-Delivery": deliveryId,
    "X-Relay-Event": `evt_test_${randomUUID().replaceAll("-", "").slice(0, 16)}`,
    "X-Relay-Event-Type": opts.eventType ?? "test.event",
    "X-Relay-Attempt": String(opts.attempt ?? 1),
  };
  const lines: string[] = [];
  if (opts.signed && Object.keys(opts.signed).length > 0) {
    headers["X-Relay-Signed-Headers"] = Object.keys(opts.signed).map((n) => n.toLowerCase()).sort().join(",");
    for (const [name, value] of Object.entries(opts.signed)) {
      headers[name] = value;
      lines.push(`${name.toLowerCase()}:${value.trim()}`);
    }
    lines.sort();
  }
  const string = canonical(deliveryId, t, lines, body);
  headers["X-Relay-Signature"] = `t=${t},${secrets.map((s) => `v1=${sign(s, string)}`).join(",")}`;
  return headers;
}
