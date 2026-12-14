// Node http helpers: read a request's raw body and verify it before any JSON parsing.
//
//   import { verifyRequest } from "@relaybox/relaysig/node";
//   http.createServer(async (req, res) => {
//     const body = await verifyRequest(req, [process.env.RELAY_WEBHOOK_SECRET!]);
//     ...
//   });

import type { IncomingMessage } from "node:http";
import { verify, type VerifyOptions } from "./index.ts";

/** The most body read (1 MiB); a larger request is refused before verification. */
export const MAX_BODY = 1 << 20;

/** Read a request's body as received. */
export async function readBody(req: IncomingMessage, limit = MAX_BODY): Promise<Buffer> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const buf = typeof chunk === "string" ? Buffer.from(chunk) : (chunk as Buffer);
    size += buf.length;
    if (size > limit) throw new RangeError(`relaysig: body larger than ${limit} bytes`);
    chunks.push(buf);
  }
  return Buffer.concat(chunks);
}

/** Read and verify a request; resolves to its body, rejects with a SignatureError. */
export async function verifyRequest(req: IncomingMessage, secrets: readonly string[], opts: VerifyOptions = {}): Promise<Buffer> {
  const body = await readBody(req);
  verify(req.headers, body, secrets, opts);
  return body;
}
