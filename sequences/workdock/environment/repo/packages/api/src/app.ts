// The API: one Fastify app that serves /api/* and the built client.
//
//   root            cookies, the session hook (every request), errors, the client bundle,
//                   the legacy settings API
//   mainScope       the permission guard; the core routes (src/routes/*.ts, loaded in name order)
//                   and the built-in core extension
//   extensionScope  every other extension (ADR 0001)
import { readdir, readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import fastifyStatic from "@fastify/static";
import { createHash } from "node:crypto";
import { tokenAuth } from "./tokens/auth.js";
import Fastify, { type FastifyBaseLogger, type FastifyInstance, type RawReplyDefaultExpression,
  type RawRequestDefaultExpression, type RawServerDefault } from "fastify";
import cookie from "@fastify/cookie";
import type { TypeBoxTypeProvider } from "@fastify/type-provider-typebox";
import { guard } from "./auth/guard.js";
import { sessionHook } from "./auth/session.js";
import { registerCore, registerExtensions } from "./extensions/host.js";
import { errorHandler, notFound } from "./http/errors.js";
import legacySettingsRoutes from "./legacy/settingsRoutes.js";

export type Api = FastifyInstance<
  RawServerDefault,
  RawRequestDefaultExpression,
  RawReplyDefaultExpression,
  FastifyBaseLogger,
  TypeBoxTypeProvider
>;

const CLIENT_DIST = fileURLToPath(new URL("../../client/dist/", import.meta.url));

async function clientVersion(): Promise<string> {
  return readFile(CLIENT_DIST + "index.html", "utf8").catch(() => "no client build");
}

async function registerClient(app: Api): Promise<void> {
  await app.register(fastifyStatic, { root: CLIENT_DIST, serve: false });
  app.get("/*", { config: { public: true } }, async (request, reply) => {
    if (request.url.startsWith("/api/")) return reply.code(404).send({ error: "not_found" });
    const path = request.url.split("?")[0].replace(/^\/+/, "");
    if (path && !path.includes("..") && (await readFile(CLIENT_DIST + path).then(() => true, () => false))) {
      return reply.sendFile(path);
    }
    return reply.type("text/html").sendFile("index.html");
  });
}

export interface RouteInfo {
  method: string;
  url: string;
  permission: string | null;
  public: boolean;
  scope: string;
}

const routes = new Map<string, RouteInfo>();

/** Every route as it was registered, with the scope that registered it (`dockctl routes`). */
export function routeTable(): RouteInfo[] {
  return [...routes.values()];
}

// onRoute hooks of a scope also run for the routes of its children: the innermost scope names it.
function recordRoutes(instance: Api, scope: string): void {
  instance.addHook("onRoute", (route) => {
    const methods = Array.isArray(route.method) ? route.method : [route.method];
    for (const method of methods) {
      if (method === "HEAD") continue;
      const key = `${method} ${route.url}`;
      if (scope === "root" && routes.has(key)) continue;
      const config = (route.config ?? {}) as { permission?: string; public?: boolean };
      routes.set(key, { method, url: route.url, permission: config.permission ?? null, public: Boolean(config.public), scope });
    }
  });
}

async function loadRoutes(api: Api): Promise<void> {
  const dir = new URL("./routes/", import.meta.url);
  const files = (await readdir(dir)).filter((name) => name.endsWith(".js")).sort();
  for (const name of files) {
    const module = await import(new URL(name, dir).href);
    if (typeof module.default === "function") await api.register(module.default);
  }
}

export async function buildApp(options: { logger?: boolean | object } = {}): Promise<Api> {
  const app = Fastify({ logger: options.logger ?? false }).withTypeProvider<TypeBoxTypeProvider>();
  routes.clear();
  recordRoutes(app, "root");
  await app.register(cookie);
  // API tokens (docs/adr/0009-api-tokens.md): the token hook runs before the session hook, and the
  // access log after every answer, in every scope.
  await app.register(tokenAuth);
  app.decorateRequest("session", null);
  app.decorateRequest("sessionToken", null);
  app.decorateRequest("workspace", null);
  app.decorateRequest("member", null);
  app.decorateRequest("extensions", null);
  app.setErrorHandler(errorHandler);
  app.addHook("onRequest", sessionHook);

  const version = createHash("sha256").update(await clientVersion()).digest("hex").slice(0, 12);
  app.addHook("onSend", async (_request, reply, payload) => {
    reply.header("x-workdock-version", version);
    return payload;
  });

  await app.register(async function mainScope(api: Api) {
    recordRoutes(api, "mainScope");
    api.addHook("onRequest", guard);
    await loadRoutes(api);
    await registerCore(api);
  });

  await app.register(async function extensionScope(scope: Api) {
    recordRoutes(scope, "extensionScope");
    await registerExtensions(scope);
  });

  await app.register(legacySettingsRoutes);
  await registerClient(app);
  app.setNotFoundHandler(notFound);
  return app;
}
