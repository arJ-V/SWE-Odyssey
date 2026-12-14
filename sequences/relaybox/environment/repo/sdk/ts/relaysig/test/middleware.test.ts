import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { relaysigMiddleware, type VerifiedRequest } from "../src/middleware.ts";
import { signedHeaders } from "../src/testing.ts";

async function withServer(fn: (url: string) => Promise<void>): Promise<void> {
  const mw = relaysigMiddleware(["whsec_mw"]);
  const server = http.createServer((req, res) => {
    mw(req as VerifiedRequest, res, (err) => {
      if (err) {
        res.writeHead(500).end();
        return;
      }
      res.writeHead(200).end((req as VerifiedRequest).rawBody);
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    await fn(`http://127.0.0.1:${(server.address() as AddressInfo).port}/hooks`);
  } finally {
    server.close();
  }
}

test("a verified request passes with its raw body", async () => {
  await withServer(async (url) => {
    const body = '{"order":"o-1"}';
    const res = await fetch(url, { method: "POST", headers: signedHeaders(body, ["whsec_mw"]), body });
    assert.equal(res.status, 200);
    assert.equal(await res.text(), body);
  });
});

test("a bad signature is refused", async () => {
  await withServer(async (url) => {
    const res = await fetch(url, { method: "POST", headers: signedHeaders("{}", ["whsec_other"]), body: "{}" });
    assert.equal(res.status, 401);
  });
});
