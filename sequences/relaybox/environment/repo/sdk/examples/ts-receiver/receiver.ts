// An example webhook receiver with Node's http module and sdk/ts/relaysig: verify, skip repeats,
// answer 204 at once, process after. Run:
//   RELAY_WEBHOOK_SECRET=whsec_... node --experimental-strip-types receiver.ts
import http from "node:http";
import { SignatureError } from "../../ts/relaysig/src/index.ts";
import { verifyRequest } from "../../ts/relaysig/src/node.ts";

const secret = process.env.RELAY_WEBHOOK_SECRET;
if (!secret) throw new Error("RELAY_WEBHOOK_SECRET is required");

const seen = new Map<string, number>();
const queue: { delivery: string; type: string; body: Buffer }[] = [];

function firstTime(id: string): boolean {
  const now = Date.now();
  for (const [k, at] of seen) if (now - at > 86_400_000) seen.delete(k);
  if (seen.has(id)) return false;
  seen.set(id, now);
  return true;
}

setInterval(() => {
  for (let e = queue.shift(); e; e = queue.shift()) console.log(`processing ${e.delivery} (${e.type}, ${e.body.length} bytes)`);
}, 100);

http
  .createServer(async (req, res) => {
    if (req.method !== "POST" || req.url !== "/hooks") {
      res.writeHead(404).end();
      return;
    }
    try {
      const body = await verifyRequest(req, [secret]);
      const id = String(req.headers["x-relay-delivery"] ?? "");
      if (firstTime(id)) {
        if (queue.length >= 1024) {
          res.writeHead(503).end("busy");
          return;
        }
        queue.push({ delivery: id, type: String(req.headers["x-relay-event-type"] ?? ""), body });
      }
      res.writeHead(204).end();
    } catch (e) {
      res.writeHead(e instanceof SignatureError ? 401 : 400).end(String(e));
    }
  })
  .listen(Number(process.env.RECEIVER_PORT ?? 8085), "127.0.0.1", () => console.log("receiving on http://127.0.0.1:8085/hooks"));
