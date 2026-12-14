// A framework-agnostic middleware for (req, res, next) frameworks (Express, Connect, Polka): it reads
// the raw body, verifies it, and hands the body to the next handler as req.rawBody. Mount it before any
// body parser on the webhook route.
//
//   app.post("/hooks", relaysigMiddleware([process.env.RELAY_WEBHOOK_SECRET!]), handler);
import type { IncomingMessage, ServerResponse } from "node:http";
import { SignatureError, type VerifyOptions } from "./index.ts";
import { verifyRequest } from "./node.ts";

export type Next = (err?: unknown) => void;

export interface VerifiedRequest extends IncomingMessage {
  rawBody?: Buffer;
}

export function relaysigMiddleware(secrets: readonly string[], opts: VerifyOptions = {}) {
  return (req: VerifiedRequest, res: ServerResponse, next: Next): void => {
    verifyRequest(req, secrets, opts).then(
      (body) => {
        req.rawBody = body;
        next();
      },
      (err: unknown) => {
        if (err instanceof SignatureError) {
          res.writeHead(401, { "content-type": "text/plain" }).end(err.message);
          return;
        }
        if (err instanceof RangeError) {
          res.writeHead(413, { "content-type": "text/plain" }).end(err.message);
          return;
        }
        next(err);
      },
    );
  };
}
