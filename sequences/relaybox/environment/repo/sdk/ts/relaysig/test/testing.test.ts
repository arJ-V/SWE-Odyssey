import { test } from "node:test";
import assert from "node:assert/strict";
import { verify, SignatureError } from "../src/index.ts";
import { signedHeaders } from "../src/testing.ts";

test("signed headers verify", () => {
  const body = '{"ok":true}';
  const headers = signedHeaders(body, ["whsec_t"], { t: 1772442000 });
  verify(Object.entries(headers), body, ["whsec_t"], { now: 1772442000 });
});

test("signed custom headers and two secrets", () => {
  const headers = signedHeaders("{}", ["whsec_a", "whsec_b"], { t: 1772442000, signed: { "X-Region": " eu " } });
  assert.equal(headers["X-Relay-Signed-Headers"], "x-region");
  verify(Object.entries(headers), "{}", ["whsec_b"], { now: 1772442000 });
  headers["X-Region"] = "us";
  assert.throws(() => verify(Object.entries(headers), "{}", ["whsec_b"], { now: 1772442000 }), SignatureError);
});

test("needs a secret", () => {
  assert.throws(() => signedHeaders("", []), TypeError);
});
