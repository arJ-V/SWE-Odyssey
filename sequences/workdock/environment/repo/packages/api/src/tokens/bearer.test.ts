// Bearers and scopes of API tokens (docs/adr/0009-api-tokens.md): what is stored of a bearer, what
// the Authorization header must look like, and what a token's scopes let it call.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { scopesAllow } from "./auth.js";
import { BEARER_PREFIX, bearerOf, hashOf, isBearer, newBearer, prefixOf } from "./bearer.js";

describe("bearers", () => {
  test("a new bearer is wdp_ and 40 base64url characters", () => {
    const { bearer } = newBearer();
    assert.ok(bearer.startsWith(BEARER_PREFIX));
    assert.equal(bearer.length, 44);
    assert.ok(isBearer(bearer));
  });

  test("the database keeps the sha256 and the first twelve characters, never the bearer", () => {
    const made = newBearer();
    assert.match(made.hash, /^[0-9a-f]{64}$/);
    assert.equal(made.hash, hashOf(made.bearer));
    assert.equal(made.prefix, made.bearer.slice(0, 12));
    assert.match(made.prefix, /^wdp_[A-Za-z0-9_-]{8}$/, "the prefix CHECK of api_tokens");
    assert.notEqual(made.hash, made.bearer);
  });

  test("bearers do not repeat", () => {
    const seen = new Set(Array.from({ length: 200 }, () => newBearer().bearer));
    assert.equal(seen.size, 200);
  });

  test("the hash is of the whole bearer", () => {
    // `printf wdp_abc | sha256sum`: what an operator compares against api_tokens.token_hash.
    assert.equal(hashOf("wdp_abc"), "d0da0a239c4fe01e3db556d0b73a9fcf3800e8cb4d8de26d3a11047fed73615d");
    assert.notEqual(hashOf("wdp_abc"), hashOf("wdp_abd"));
    assert.equal(prefixOf("wdp_0123456789abcdef"), "wdp_01234567");
  });

  test("isBearer is exact: length, alphabet and prefix", () => {
    const good = `wdp_${"a".repeat(40)}`;
    assert.equal(isBearer(good), true);
    assert.equal(isBearer(`${good}a`), false);
    assert.equal(isBearer(good.slice(0, -1)), false);
    assert.equal(isBearer(`wdp_${"a".repeat(39)}+`), false);
    assert.equal(isBearer(`wdx_${"a".repeat(40)}`), false);
  });
});

describe("the Authorization header", () => {
  const bearer = `wdp_${"b".repeat(40)}`;

  test("Bearer, any case, one credential", () => {
    assert.equal(bearerOf(`Bearer ${bearer}`), bearer);
    assert.equal(bearerOf(`bearer ${bearer}`), bearer);
    assert.equal(bearerOf(`BEARER   ${bearer}  `), bearer);
    assert.equal(bearerOf([`Bearer ${bearer}`, "Bearer other"]), bearer);
  });

  test("anything that is not ours is not judged here", () => {
    assert.equal(bearerOf(undefined), null);
    assert.equal(bearerOf(""), null);
    assert.equal(bearerOf("Basic dXNlcjpwYXNz"), null);
    assert.equal(bearerOf("Bearer eyJhbGciOiJIUzI1NiJ9.e30.x"), null);
    assert.equal(bearerOf(`Bearer ${bearer} extra`), null);
  });

  test("a malformed wdp_ credential is still ours (and is refused by the hook)", () => {
    assert.equal(bearerOf("Bearer wdp_short"), "wdp_short");
    assert.equal(isBearer("wdp_short"), false);
  });
});

describe("scopes", () => {
  test("a route is callable when its permission is one of the token's scopes", () => {
    assert.equal(scopesAllow(["projects.read", "tasks.write"], "tasks.write"), true);
    assert.equal(scopesAllow(["projects.read"], "tasks.write"), false);
  });

  test("a route without a permission is not callable by any token", () => {
    assert.equal(scopesAllow(["projects.read"], undefined), false);
  });

  test("scopes are names, not prefixes or patterns", () => {
    assert.equal(scopesAllow(["projects"], "projects.read"), false);
    assert.equal(scopesAllow(["projects.*"], "projects.read"), false);
    assert.equal(scopesAllow(["projects.read "], "projects.read"), false);
  });
});
