// API tokens and the access log on a scratch database (docs/runbooks/testing.md,
// docs/adr/0009-api-tokens.md): which bearers are still credentials, what the Tokens page lists,
// revocation, and the access log's filters.
import assert from "node:assert/strict";
import { after, before, describe, test } from "node:test";
import { ROLES } from "@workdock/shared";
import { scratchDatabase, type Person, type Scratch } from "../db/scratch.js";
import * as tokens from "../repos/tokens.js";
import { newBearer } from "./bearer.js";

const [OWNER, , MEMBER] = ROLES;

let s: Scratch;
let ws: { id: string };
let other: { id: string };
let people: Person[];

function make(owner: Person, name: string, expiresInDays: number | null = null) {
  const bearer = newBearer();
  return tokens
    .create(s.ctx(ws.id, owner.id), {
      name,
      hash: bearer.hash,
      prefix: bearer.prefix,
      scopes: ["projects.read"],
      role: MEMBER,
      disabled: [],
      expiresInDays,
    })
    .then((token) => ({ token, bearer }));
}

before(async () => {
  s = await scratchDatabase("tokens");
  people = await s.people(3);
  ws = await s.workspace("test-tokens");
  other = await s.workspace("test-tokens-other");
  await s.member(ws.id, people[0], OWNER);
  await s.member(ws.id, people[1], MEMBER);
  await s.member(other.id, people[2], OWNER);
});

after(async () => {
  await s?.close();
});

describe("tokens", () => {
  test("create answers the token without its bearer or hash", async () => {
    const { token, bearer } = await make(people[1], "laptop");
    assert.equal(token.type, "api_token");
    assert.equal(token.prefix, bearer.prefix);
    assert.equal(token.userId, people[1].id);
    assert.equal(token.ownerName, people[1].name);
    assert.deepEqual(token.scopes, ["projects.read"]);
    assert.equal(token.expiresAt, null);
    assert.ok(!JSON.stringify(token).includes(bearer.bearer));
    assert.ok(!JSON.stringify(token).includes(bearer.hash));
  });

  test("an expiry is days after creation", async () => {
    const { token } = await make(people[1], "ci", 30);
    const days = (Date.parse(token.expiresAt!) - Date.parse(token.createdAt)) / 86_400_000;
    assert.ok(Math.abs(days - 30) < 0.01, String(days));
  });

  test("a live bearer authenticates in its own workspace only", async () => {
    const { token, bearer } = await make(people[1], "phone");
    const found = await tokens.authenticate(s.ctx(ws.id), bearer.hash);
    assert.equal(found?.id, token.id);
    assert.equal(found?.userId, people[1].id);
    assert.equal(await tokens.authenticate(s.ctx(other.id), bearer.hash), null);
    assert.equal(await tokens.authenticate(s.ctx(ws.id), newBearer().hash), null);
  });

  test("a revoked or expired token is no credential", async () => {
    const revoked = await make(people[1], "old phone");
    await tokens.revoke(s.ctx(ws.id, people[0].id), revoked.token.id);
    assert.equal(await tokens.authenticate(s.ctx(ws.id), revoked.bearer.hash), null);

    const expired = await make(people[1], "short", 1);
    await s.sql("UPDATE api_tokens SET created_at = now() - interval '3 days', expires_at = now() - interval '1 day' WHERE id = $1", [
      expired.token.id,
    ]);
    assert.equal(await tokens.authenticate(s.ctx(ws.id), expired.bearer.hash), null);
  });

  test("list: a person's live tokens newest first; everyone's; inactive ones on request", async () => {
    const mine = await tokens.list(s.ctx(ws.id), { userId: people[1].id, inactive: false });
    assert.deepEqual(mine.map((t) => t.name), ["phone", "ci", "laptop"]);
    const all = await tokens.list(s.ctx(ws.id), { userId: people[1].id, inactive: true });
    assert.deepEqual(new Set(all.map((t) => t.name)), new Set(["short", "old phone", "phone", "ci", "laptop"]));
    await make(people[0], "owner's");
    const everyone = await tokens.list(s.ctx(ws.id), { userId: null, inactive: false });
    assert.equal(everyone.length, 4);
    assert.deepEqual(await tokens.list(s.ctx(other.id), { userId: null, inactive: true }), []);
  });

  test("revoking twice keeps the first revocation", async () => {
    const { token } = await make(people[1], "twice");
    const first = await tokens.revoke(s.ctx(ws.id, people[1].id), token.id);
    const second = await tokens.revoke(s.ctx(ws.id, people[0].id), token.id);
    assert.ok(first?.revokedAt);
    assert.equal(second?.revokedAt, first?.revokedAt);
    const [row] = await s.sql<{ revoked_by: string }>("SELECT revoked_by FROM api_tokens WHERE id = $1", [token.id]);
    assert.equal(row.revoked_by, people[1].id);
  });

  test("another workspace's token cannot be revoked from here", async () => {
    const { token } = await make(people[1], "kept");
    assert.equal(await tokens.revoke(s.ctx(other.id, people[2].id), token.id), null);
    assert.equal((await tokens.get(s.ctx(ws.id), token.id))?.revokedAt, null);
  });

  test("touch notes use at most once a minute", async () => {
    const { token } = await make(people[1], "touched");
    await tokens.touch(s.ctx(ws.id), token.id);
    const first = (await tokens.get(s.ctx(ws.id), token.id))!.lastUsedAt;
    assert.ok(first);
    await tokens.touch(s.ctx(ws.id), token.id);
    assert.equal((await tokens.get(s.ctx(ws.id), token.id))!.lastUsedAt, first);
  });

  test("the database refuses a token without scopes, or a malformed prefix", async () => {
    const bearer = newBearer();
    const base = { name: "bad", hash: bearer.hash, prefix: bearer.prefix, scopes: ["projects.read"], role: MEMBER, disabled: [], expiresInDays: null };
    await assert.rejects(tokens.create(s.ctx(ws.id, people[1].id), { ...base, scopes: [] }), (e: { code?: string }) => e.code === "23514");
    await assert.rejects(tokens.create(s.ctx(ws.id, people[1].id), { ...base, prefix: "wdp_" }), (e: { code?: string }) => e.code === "23514");
  });
});

describe("the access log", () => {
  test("newest first, with the token's name and prefix", async () => {
    const { token } = await make(people[1], "logger");
    const line = { method: "GET", route: "/api/w/:ws/projects", path: "/api/w/test-tokens/projects", userAgent: "test" };
    await tokens.logAccess(s.ctx(ws.id, people[1].id), { ...line, auth: "token", tokenId: token.id, status: 200 });
    await tokens.logAccess(s.ctx(ws.id, people[1].id), { ...line, auth: "token", tokenId: token.id, status: 403 });
    await tokens.logAccess(s.ctx(ws.id, people[0].id), { ...line, auth: "session", tokenId: null, status: 200 });
    const all = await tokens.accessLog(s.ctx(ws.id));
    assert.deepEqual(all.map((e) => [e.auth, e.status]), [["session", 200], ["token", 403], ["token", 200]]);
    assert.equal(all[1].tokenName, "logger");
    assert.equal(all[1].tokenPrefix, token.prefix);
    assert.equal(all[0].tokenId, null);
    assert.equal(all[0].userName, people[0].name);
  });

  test("filters: auth, person, token, limit, before", async () => {
    assert.equal((await tokens.accessLog(s.ctx(ws.id), { auth: "session" })).length, 1);
    assert.equal((await tokens.accessLog(s.ctx(ws.id), { userId: people[1].id })).length, 2);
    const byToken = await tokens.accessLog(s.ctx(ws.id), { auth: "token" });
    assert.equal((await tokens.accessLog(s.ctx(ws.id), { tokenId: byToken[0].tokenId! })).length, 2);
    const [newest] = await tokens.accessLog(s.ctx(ws.id), { limit: 1 });
    const older = await tokens.accessLog(s.ctx(ws.id), { before: newest.id });
    assert.equal(older.length, 2);
    assert.ok(older.every((e) => Number(e.id) < Number(newest.id)));
    assert.deepEqual(await tokens.accessLog(s.ctx(other.id)), []);
  });

  test("a session request cannot name a token (the table's rule)", async () => {
    const { token } = await make(people[1], "mismatch");
    await assert.rejects(
      tokens.logAccess(s.ctx(ws.id, people[1].id), {
        auth: "session", tokenId: token.id, method: "GET", route: "/x", path: "/x", status: 200, userAgent: null,
      }),
      (e: { code?: string }) => e.code === "23514",
    );
  });
});
