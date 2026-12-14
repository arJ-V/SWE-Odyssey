import { CaveatInvalid, Client, GatewayError, TokenInvalid, attenuate, getDefaultClient, DEFAULT_GATEWAY } from "../src/index";
import { equal, ok, test, throwsAsync } from "./harness";
import { fakeFetch, houseError, Seen, token } from "./support";

test("attenuate posts the request with the parent as bearer", async () => {
  const seen: Seen[] = [];
  const client = new Client("http://gw.test/", { fetch: fakeFetch(200, '{"token": "gk1.child.sig"}', seen) });
  equal(await client.attenuate(token("root"), { scopes: ["orders:read"], label: "nightly-report" }), "gk1.child.sig");
  equal(seen.length, 1);
  equal(seen[0].url, "http://gw.test/v1/tokens/child");
  equal(seen[0].init.method, "POST");
  const headers = seen[0].init.headers as Record<string, string>;
  equal(headers.Authorization, `Bearer ${token("root")}`);
  ok(headers["User-Agent"].startsWith("gktoken-ts/"));
  equal(JSON.parse(String(seen[0].init.body)), { scopes: ["orders:read"], label: "nightly-report" });
});

test("the child is returned as the gateway minted it", async () => {
  const client = new Client("http://gw.test", { fetch: fakeFetch(200, '{"token": "anything~the.gateway-says"}', []) });
  equal(await client.attenuate(token("root"), {}), "anything~the.gateway-says");
});

test("a refusal carries the gateway's code", async () => {
  const client = new Client("http://gw.test", { fetch: fakeFetch(401, houseError("token_expired", "The token has expired.", "c-42"), []) });
  const e = await throwsAsync(() => client.attenuate(token("root"), {}));
  ok(e instanceof GatewayError);
  equal([e.code, e.status, e.correlationId], ["token_expired", 401, "c-42"]);
  ok(e.message.includes("correlation id c-42"), e.message);
});

test("an answer that is not a house error", async () => {
  const client = new Client("http://gw.test", { fetch: fakeFetch(502, "<html>bad gateway</html>", []) });
  const e = await throwsAsync(() => client.attenuate(token("root"), {}));
  equal([e.code, e.status], ["bad_response", 502]);
});

test("an answer without a token, or not JSON", async () => {
  for (const body of ['{"child": "x"}', "ok", "[1]"]) {
    const client = new Client("http://gw.test", { fetch: fakeFetch(200, body, []) });
    equal((await throwsAsync(() => client.attenuate(token("root"), {}))).code, "bad_response", body);
  }
});

test("an unreachable gateway", async () => {
  const e = await throwsAsync(() => new Client("http://127.0.0.1:1", { timeoutMs: 2000 }).attenuate(token("root"), {}));
  ok(e instanceof GatewayError);
  equal([e.code, e.status], ["gateway_unreachable", undefined]);
});

test("nothing is sent for a bad parent or caveat", async () => {
  const seen: Seen[] = [];
  const client = new Client("http://gw.test", { fetch: fakeFetch(200, '{"token": "x"}', seen) });
  ok((await throwsAsync(() => client.attenuate("gkk_t-devco_0123", {}))) instanceof TokenInvalid);
  ok((await throwsAsync(() => client.attenuate(token("root"), { expires_in: 0 }))) instanceof CaveatInvalid);
  equal(seen.length, 0);
});

test("the environment names the default gateway", () => {
  const before = process.env.GK_GATEWAY;
  try {
    process.env.GK_GATEWAY = "http://gw.example:9000/";
    equal(getDefaultClient().gateway, "http://gw.example:9000");
    delete process.env.GK_GATEWAY;
    equal(getDefaultClient().gateway, DEFAULT_GATEWAY);
  } finally {
    if (before === undefined) delete process.env.GK_GATEWAY;
    else process.env.GK_GATEWAY = before;
  }
});

test("an explicit client wins", async () => {
  const seen: Seen[] = [];
  await attenuate(token("child"), { label: "subcontractor" }, new Client("http://gw.test", { fetch: fakeFetch(200, '{"token": "x"}', seen) }));
  equal(JSON.parse(String(seen[0].init.body)), { scopes: ["orders:read"], path_prefix: "/t/t-devco/orders/2026", label: "subcontractor" });
});
