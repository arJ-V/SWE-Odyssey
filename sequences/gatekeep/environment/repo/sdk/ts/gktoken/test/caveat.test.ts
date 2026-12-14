import { CaveatInvalid, caveatOf, inspect, toRequest } from "../src/index";
import { equal, ok, test, throws } from "./harness";
import { token } from "./support";

test("a caveat is copied and checked", () => {
  const scopes = ["orders:read"];
  const c = caveatOf({ scopes, label: "nightly-report" });
  scopes.push("orders:write");
  equal(c, { scopes: ["orders:read"], label: "nightly-report" });
});

test("unknown fields are named", () => {
  const e = throws(() => caveatOf({ scope: [], ttl: 5 }));
  ok(e instanceof CaveatInvalid);
  ok(String(e.message).includes("scope, ttl"), e.message);
});

test("not an object", () => {
  for (const bad of [null, ["orders:read"], "x"]) ok(throws(() => caveatOf(bad)) instanceof CaveatInvalid);
});

test("prefixes", () => {
  for (const good of ["/", "/t/t-devco/orders", "/t/t-devco/orders/2026"]) caveatOf({ prefix: good });
  for (const bad of ["", "t/x", "/t//x", "/t/x/", "/t/./x", "/t/x/..", "/t/a%2Fb", "/t/x?y=1", "/t/x#f"]) {
    ok(throws(() => caveatOf({ prefix: bad })) instanceof CaveatInvalid, bad);
  }
});

test("labels", () => {
  caveatOf({ label: "a" });
  caveatOf({ label: "x".repeat(64) });
  for (const bad of ["", "x".repeat(65), "two words", "tab\there", "café", 7]) {
    ok(throws(() => caveatOf({ label: bad })) instanceof CaveatInvalid, String(bad));
  }
});

test("lifetimes", () => {
  caveatOf({ expires_in: 1 });
  for (const bad of [0, -1, 1.5, true, "60"]) ok(throws(() => caveatOf({ expires_in: bad })) instanceof CaveatInvalid, String(bad));
});

test("the request keeps what the caveat leaves out", () => {
  equal(toRequest({}, inspect(token("root-with-prefix"))), { scopes: ["orders:read", "orders:write"], path_prefix: "/t/t-devco/orders" });
});

test("the request carries what the caveat names", () => {
  const body = toRequest({ scopes: [], expires_in: 30, prefix: "/t/t-devco/invoices", label: "audit" }, inspect(token("root")));
  equal(body, { scopes: [], expires_in_s: 30, path_prefix: "/t/t-devco/invoices", label: "audit" });
});
