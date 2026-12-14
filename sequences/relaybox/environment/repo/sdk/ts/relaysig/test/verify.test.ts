import { test } from "node:test";
import assert from "node:assert/strict";
import { canonical, isValid, parseSignature, reserved, sign, signedHeaderLines, SignatureError, verify } from "../src/index.ts";

const SECRET = "whsec_dGVzdA";
const OLD = "whsec_b2xk";
const T = 1772442000;

function signed(body = '{"n":1}', secrets = [SECRET], custom: [string, string][] = []): { headers: [string, string][]; body: string } {
  const lines = custom.map(([n, v]) => `${n.toLowerCase()}:${v.trim()}`).sort();
  const string = canonical("dlv_1", T, lines, body);
  const headers: [string, string][] = [...custom];
  if (custom.length > 0) headers.push(["X-Relay-Signed-Headers", custom.map(([n]) => n.toLowerCase()).join(",")]);
  headers.push(["X-Relay-Delivery", "dlv_1"]);
  headers.push(["X-Relay-Signature", `t=${T},${secrets.map((s) => `v1=${sign(s, string)}`).join(",")}`]);
  return { headers, body };
}

function reason(fn: () => void): string {
  try {
    fn();
  } catch (e) {
    if (e instanceof SignatureError) return e.reason;
    throw e;
  }
  return "passed";
}

test("a signed request passes", () => {
  const { headers, body } = signed();
  verify(headers, body, [SECRET], { now: T });
});

test("header objects of any case pass", () => {
  const { headers, body } = signed();
  const obj = Object.fromEntries(headers.map(([n, v]) => [n.toUpperCase(), v]));
  verify(obj, body, [SECRET], { now: T });
  const h = new Headers(headers);
  verify(h, body, [SECRET], { now: T });
});

test("a changed body fails", () => {
  const { headers } = signed();
  assert.equal(reason(() => verify(headers, '{"n":2}', [SECRET], { now: T })), "mismatch");
});

test("the tolerance is 300 s each way", () => {
  const { headers, body } = signed();
  verify(headers, body, [SECRET], { now: T + 300 });
  assert.equal(reason(() => verify(headers, body, [SECRET], { now: T + 301 })), "expired");
  assert.equal(reason(() => verify(headers, body, [SECRET], { now: T - 301 })), "expired");
});

test("during a rotation either secret passes", () => {
  const { headers, body } = signed('{"n":1}', [OLD, SECRET]);
  verify(headers, body, [SECRET], { now: T });
  verify(headers, body, [OLD], { now: T });
  assert.equal(reason(() => verify(headers, body, ["whsec_other"], { now: T })), "mismatch");
});

test("signed custom headers are covered", () => {
  const { headers, body } = signed('{"n":1}', [SECRET], [["X-Tenant-Region", " eu-west "], ["X-Partner", "acme"]]);
  verify(headers, body, [SECRET], { now: T });
  const tampered = headers.map(([n, v]): [string, string] => [n, n === "X-Partner" ? "evil" : v]);
  assert.equal(reason(() => verify(tampered, body, [SECRET], { now: T })), "mismatch");
  const missing = headers.filter(([n]) => n !== "X-Partner");
  assert.equal(reason(() => verify(missing, body, [SECRET], { now: T })), "malformed");
});

test("signed header lines are lower-cased, trimmed and sorted", () => {
  assert.deepEqual(signedHeaderLines([["X-B", " 2 "], ["x-a", "1"], ["X-Relay-Signed-Headers", "x-b, X-A"]]), ["x-a:1", "x-b:2"]);
  assert.deepEqual(signedHeaderLines([["X-A", "1"]]), []);
});

test("signature headers parse", () => {
  assert.deepEqual(parseSignature("t=5,v1=aa,v2=zz,v1=bb"), { t: 5, signatures: ["aa", "bb"] });
  for (const bad of ["v1=aa", "t=5", "t=x,v1=aa", "t=1,t=2,v1=aa", "garbage"]) {
    assert.throws(() => parseSignature(bad), SignatureError, bad);
  }
});

test("no signature and no delivery id", () => {
  assert.equal(reason(() => verify([["X-Relay-Delivery", "d"]], "", [SECRET], { now: T })), "no-signature");
  const { headers, body } = signed();
  assert.equal(reason(() => verify(headers.filter(([n]) => n !== "X-Relay-Delivery"), body, [SECRET], { now: T })), "malformed");
  assert.throws(() => verify(headers, body, []), TypeError);
});

test("reserved names", () => {
  for (const n of ["Host", "content-type", "X-Relay-Anything", " user-agent "]) assert.ok(reserved(n), n);
  assert.ok(!reserved("X-Partner"));
});

test("isValid", () => {
  const { headers, body } = signed();
  assert.ok(isValid(headers, body, [SECRET], { now: T }));
  assert.ok(!isValid(headers, body + " ", [SECRET], { now: T }));
});
