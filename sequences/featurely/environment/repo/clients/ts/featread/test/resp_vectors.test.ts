import assert from "node:assert/strict";
import { createServer } from "node:net";
import { test } from "node:test";
import { Connection, Parser, RedisError, encodeCommand, parseURL } from "../src/resp.ts";
import { RedisStore } from "../src/store.ts";
import { compute } from "../src/vectors.ts";
import * as keys from "../src/keys.ts";

const enc = (s: string) => new TextEncoder().encode(s);
const bulk = (s: string) => `$${enc(s).length}\r\n${s}\r\n`;

test("parseURL", () => {
  assert.deepEqual(parseURL("redis://builder:s3cret@redis:6380/28"), {
    host: "redis", port: 6380, username: "builder", password: "s3cret", db: 28, timeoutMs: 10_000,
  });
  assert.equal(parseURL("redis://onlypass@localhost").password, "onlypass");
  assert.equal(parseURL("redis://localhost").port, 6379);
  assert.throws(() => parseURL("http://h"));
  assert.throws(() => parseURL("redis://h/x"));
});

test("the parser takes replies split anywhere", () => {
  const wire = enc("+OK\r\n:-7\r\n" + bulk("a\r\nb") + "$-1\r\n*2\r\n" + bulk("x") + "*-1\r\n-ERR no\r\n");
  const p = new Parser();
  const got: unknown[] = [];
  for (const byte of wire) {
    p.feed(Uint8Array.of(byte));
    for (let r = p.next(); r !== undefined; r = p.next()) got.push(r);
  }
  assert.equal(got.length, 6);
  assert.deepEqual(got.slice(0, 2), ["OK", -7]);
  assert.equal(new TextDecoder().decode(got[2] as Uint8Array), "a\r\nb");
  assert.equal(got[3], null);
  assert.equal(new TextDecoder().decode((got[4] as Uint8Array[])[0]), "x");
  assert.ok(got[5] instanceof RedisError);
  assert.equal(new TextDecoder().decode(encodeCommand(["GET", "k"])), "*2\r\n$3\r\nGET\r\n$1\r\nk\r\n");
});

test("a store over a socket: auth, select, pipelined HMGET, SCAN", async () => {
  const seen: string[] = [];
  const sockets = new Set<import("node:net").Socket>();
  const server = createServer((sock) => {
    sockets.add(sock);
    const p = new Parser();
    sock.on("data", (chunk: Uint8Array) => {
      p.feed(chunk);
      for (let r = p.next(); r !== undefined; r = p.next()) {
        const args = (r as Uint8Array[]).map((b) => new TextDecoder().decode(b));
        seen.push(args.join(" "));
        if (args[0] === "AUTH") sock.write(args[2] === "pw" ? "+OK\r\n" : "-WRONGPASS\r\n");
        else if (args[0] === "SELECT") sock.write("+OK\r\n");
        else if (args[0] === "HMGET") sock.write(`*${args.length - 2}\r\n` + args.slice(2).map((f) => (f === "x" ? "$-1\r\n" : bulk(f))).join(""));
        else if (args[0] === "GET") sock.write("$-1\r\n");
        else if (args[0] === "SCAN") {
          sock.write(args[1] === "0" ? "*2\r\n" + bulk("5") + "*1\r\n" + bulk("fl:v:a") : "*2\r\n" + bulk("0") + "*1\r\n" + bulk("fl:v:b"));
        } else sock.write("-ERR unknown\r\n");
      }
    });
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  const port = (server.address() as { port: number }).port;
  try {
    const store = await RedisStore.open(`redis://reader:pw@127.0.0.1:${port}/3`);
    const rows = await store.hmget([{ key: "h1", fields: ["a", "x"] }, { key: "h2", fields: ["b"] }]);
    assert.equal(new TextDecoder().decode(rows[0][0]!), "a");
    assert.equal(rows[0][1], null);
    assert.equal(new TextDecoder().decode(rows[1][0]!), "b");
    assert.equal(await store.get("k"), null);
    const scanned: string[] = [];
    await store.scan("fl:v:*", (k) => scanned.push(k));
    assert.deepEqual(scanned, ["fl:v:a", "fl:v:b"]);
    store.close();
    assert.deepEqual(seen.slice(0, 2), ["AUTH reader pw", "SELECT 3"]);
    await assert.rejects(Connection.open(parseURL(`redis://reader:nope@127.0.0.1:${port}`)), RedisError);
  } finally {
    for (const s of sockets) s.destroy();
    server.close();
  }
});

test("the vectors answer", () => {
  const answer = compute({
    vectors: {
      online_key: [{ view: "test_core", entity: "d_0001", version: 1 }],
      decode_key: [{ key: "fl:_sys:cursor:orders" }, { key: "nope" }],
      slot: [{ ref: "test_visits_30d@1" }, { ref: "unknown@1" }],
      codec: [{ dtype: "float64", value: 4150.0, hex: "4640b0360000000000" }, { dtype: "decimal", value: 1, hex: "4e" }],
    },
    slots: { "test_visits_30d@1": { name: "test_visits_30d", version: 1, view: "test_core", mode: "batch", online: true } },
    keys: { "t@1": { view: "test_depot", version: 1, mode: "streaming" } },
    probe_ids: ["a*b"],
    decode: ["fl:st:test_depot:a*b"],
  }) as Record<string, any>;
  assert.equal(answer.reader, "ts");
  assert.equal(answer.key_format, keys.KEY_FORMAT);
  assert.equal(answer.vectors.online_key[0], keys.onlineKey("test_core", "d_0001"));
  assert.deepEqual(answer.vectors.decode_key, [{ kind: "system", view: null, entity: null, version: null }, null]);
  assert.notEqual(answer.vectors.slot[0], null);
  assert.equal(answer.vectors.slot[1], null);
  assert.deepEqual(answer.vectors.codec[0], { hex: "4640b0360000000000", decoded: 4150 });
  assert.match(answer.vectors.codec[1].error, /decimal/);
  assert.equal(answer.keys["t@1"]["a*b"], keys.bucketKey("test_depot", "a*b"));
  assert.equal(answer.decode[0].entity, "a*b");
});
