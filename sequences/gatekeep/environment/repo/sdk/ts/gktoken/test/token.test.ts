import { asPlain, expired, inspect, isToken, TokenInvalid } from "../src/index";
import { decode, encode } from "../src/base64url";
import { equal, ok, test, throws } from "./harness";
import { readVector, token } from "./support";

test("a root token", () => {
  const info = inspect(token("root"));
  equal(info.kind, "root");
  equal(info.tenant, "t-devco");
  equal([...info.scopes], ["orders:read", "invoices:read"]);
  equal(info.prefix, null);
  equal(info.signature.length, 32);
});

test("a child names its parent", () => {
  const info = inspect(token("child"));
  equal(info.kind, "child");
  equal(info.parent, "v-root-1");
  equal(info.prefix, "/t/t-devco/orders/2026");
});

test("surrounding whitespace is ignored", () => {
  equal(asPlain(inspect(`  ${token("root")}\n`)), asPlain(inspect(token("root"))));
});

test("expiry is by the caller's clock", () => {
  ok(expired(inspect(token("expired"))));
  ok(!expired(inspect(token("expired")), 1_600_000_000));
  ok(!expired(inspect(token("root"))));
});

test("the plain inspection is the vector's", () => {
  for (const t of readVector("roots.json").tokens) equal(asPlain(inspect(t.token)), t.inspect, t.name);
});

test("an API key is named as such", () => {
  const e = throws(() => inspect("gkk_t-devco_0123"));
  ok(e instanceof TokenInvalid);
  equal(e.code, "token_invalid");
  ok(String(e.message).includes("API key"));
});

test("a fractional expiry is not seconds", () => {
  const body = encode(new TextEncoder().encode('{"jti":"x","ten":"t-devco","sub":"s","scp":[],"exp":1.5}'));
  ok(throws(() => inspect(`gk1.${body}.AAAA`)) instanceof TokenInvalid);
});

test("isToken", () => {
  ok(isToken(token("root")));
  ok(!isToken("gk1.x"));
});

test("base64url round trips", () => {
  for (const n of [0, 1, 2, 3, 4, 255]) {
    const data = Uint8Array.from({ length: n }, (_, i) => (i * 7) & 0xff);
    equal(Array.from(decode(encode(data))), Array.from(data), `length ${n}`);
  }
});

test("base64url is strict", () => {
  for (const bad of ["YQ==", "a+b/", "a b", "abcde"]) ok(throws(() => decode(bad)) instanceof RangeError, bad);
});
