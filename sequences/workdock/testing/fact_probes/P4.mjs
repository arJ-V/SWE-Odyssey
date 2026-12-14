// P4: Fastify 5 exposes route config as request.routeOptions.config; request.routeConfig is gone.
import Fastify from "fastify";
import { checks } from "./_check.mjs";

const c = checks("P4");
const app = Fastify();
let options, legacy;
app.addHook("onRequest", async (request) => {
  options = request.routeOptions.config;
  legacy = request.routeConfig;
});
app.get("/r", { config: { permission: "projects.read" } }, async () => ({}));
await app.inject({ url: "/r" });
c.check(options?.permission === "projects.read", `routeOptions.config.permission = ${options?.permission}`);
c.check(legacy === undefined, `request.routeConfig = ${legacy}`);
c.done();
