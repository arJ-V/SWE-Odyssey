// P1: Fastify encapsulation. A hook added inside a plugin registered without fastify-plugin runs
// only for the routes of that plugin and its children; with fastify-plugin it escapes to the parent.
import Fastify from "fastify";
import fp from "fastify-plugin";
import { checks } from "./_check.mjs";

const c = checks("P1");
const seen = [];
const app = Fastify();
await app.register(async function mainScope(api) {
  api.addHook("onRequest", async (request) => seen.push(`guard:${request.url}`));
  api.get("/core", async () => ({ ok: true }));
  await api.register(async function child(inner) {
    inner.get("/core/child", async () => ({ ok: true }));
  });
});
await app.register(async function extensionScope(scope) {
  scope.get("/ext", async () => ({ ok: true }));
});
await app.register(fp(async function wrapped(api) {
  api.addHook("onRequest", async (request) => seen.push(`wrapped:${request.url}`));
}));
app.get("/root", async () => ({ ok: true }));
for (const url of ["/core", "/core/child", "/ext", "/root"]) await app.inject({ url });
c.check(seen.includes("guard:/core"), "a hook in mainScope runs for mainScope's own route");
c.check(seen.includes("guard:/core/child"), "... and for its child plugin's route");
c.check(!seen.includes("guard:/ext"), "... and not for the sibling extensionScope's route");
c.check(!seen.includes("guard:/root"), "... nor for a root route");
c.check(["/core", "/core/child", "/ext", "/root"].every((u) => seen.includes(`wrapped:${u}`)),
  "a hook in a plugin wrapped with fastify-plugin runs for every route (root level)");
console.log(`  observed: ${seen.join(", ")}`);
c.done();
