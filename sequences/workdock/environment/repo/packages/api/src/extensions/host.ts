// The extension host. It reads the generated registry (registry.gen.ts: every manifest and its
// server module, written by `dockctl gen`) and calls each module's `register(ext)`. The built-in
// core extension registers in the API's main scope, next to the core routes; the other extensions
// register in a scope of their own, so their hooks and decorators cannot reach core routes
// (ADR 0001). The host API is documented in docs/runbooks/new-extension.md.
import { AsyncLocalStorage } from "node:async_hooks";
import type { FastifyInstance, FastifyRequest, FastifySchema } from "fastify";
import { FormatRegistry } from "@sinclair/typebox";
import { Value } from "@sinclair/typebox/value";
import {
  AppError,
  ManifestSchema,
  Type,
  type CommandCtx,
  type DataApi,
  type ExtensionHost,
  type Manifest,
  type RawRoutes,
  type ServerExtension,
  type TSchema,
} from "@workdock/shared";
import type { Api } from "../app.js";
import type { Queryable } from "../db/pool.js";
import { doom, inSavepoint, inTransaction, tenant } from "../db/tenant.js";
import * as activity from "../repos/activity.js";
import { contextForMember, contextOf, dataApi } from "./context.js";
import { extensions } from "./registry.gen.js";

// The formats the shared schemas use, for checking `ext.run` arguments (Fastify's validator knows
// them already).
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
if (!FormatRegistry.Has("uuid")) FormatRegistry.Set("uuid", (value) => UUID.test(value));

interface Dispatch {
  id: string;
  extensionId: string;
  args: TSchema;
  /** The manifest's `activity`: whether a successful run is recorded (ADR 0007). */
  activity: "record" | "none" | undefined;
  handler: (ctx: CommandCtx, args: any) => Promise<unknown>;
}

/** The command being run, as the commands it runs with `ext.run` see it (their `via`). */
interface Running {
  id: string;
  subjectId: string | null;
}

/** The dispatch table: every server command, by id. Command routes and `ext.run` both use it. */
const dispatch = new Map<string, Dispatch>();
/** The request being handled, for `ext.contextAs`, and the command running in it. */
const current = new AsyncLocalStorage<{ request: FastifyRequest; db?: Queryable; command?: Running }>();

/** Arguments that name what a command works on, and how to read that before the command runs: the
 * `before` of its activity event. The first one present in the arguments is the subject. */
const SUBJECTS: [string, (data: DataApi, id: string) => Promise<unknown>][] = [
  ["projectId", (data, id) => data.projects.get(id)],
  ["taskId", (data, id) => data.tasks.get(id)],
  ["labelId", (data, id) => data.labels.get(id)],
  ["macroId", (data, id) => data.macros.get(id)],
];

function subjectOf(args: unknown): { load: (data: DataApi, id: string) => Promise<unknown>; id: string } | null {
  if (typeof args !== "object" || args === null) return null;
  for (const [name, load] of SUBJECTS) {
    const id = (args as Record<string, unknown>)[name];
    if (typeof id === "string") return { load, id };
  }
  return null;
}

function isEntity(value: unknown): value is { type: string; id: string } {
  return typeof value === "object" && value !== null && typeof (value as { type?: unknown }).type === "string" &&
    typeof (value as { id?: unknown }).id === "string";
}

/** Runs a command from the dispatch table and, when its manifest says "record", records it in the
 * activity log in the same transaction: the person of `ctx` as the actor, the command that ran it
 * (if any) as `via`, the entity it worked on before and after. A failed command records nothing. */
async function execute(target: Dispatch, ctx: CommandCtx, args: unknown, db: Queryable | undefined, via: Running | null) {
  const store = current.getStore();
  const subject = subjectOf(args);
  const running: Running = { id: target.id, subjectId: subject?.id ?? null };
  if (target.activity !== "record" || !db || !store) {
    return store ? current.run({ ...store, command: running }, () => target.handler(ctx, args)) : target.handler(ctx, args);
  }
  const t = tenant(ctx.workspace.id, ctx.member.userId, db);
  const before = subject ? await subject.load(dataApi(t), subject.id) : null;
  const result = await current.run({ ...store, command: running }, () => target.handler(ctx, args));
  const entity = isEntity(result) ? result : isEntity(before) ? before : null;
  await activity.record(t, {
    actorId: ctx.member.userId,
    action: target.id,
    via: via?.id ?? null,
    viaId: via?.subjectId ?? null,
    entity: entity?.type ?? target.extensionId,
    entityId: entity?.id ?? subject?.id ?? null,
    before: before ?? null,
    after: result ?? null,
    detail: args,
  });
  return result;
}

/** A dispatch-table handler: when a command run through the table fails, the transaction it shares
 * with its caller can no longer commit (pool.ts), whatever the caller does with the error. */
function failing(handler: Dispatch["handler"]): Dispatch["handler"] {
  return async (ctx, args) => {
    try {
      return await handler(ctx, args);
    } catch (error) {
      doom(current.getStore()?.db);
      throw error;
    }
  };
}

let savepoints = 0;

export function extensionIds(): string[] {
  return extensions.map((entry) => entry.manifest.id);
}

export function manifests(): Manifest[] {
  return extensions.map((entry) => entry.manifest);
}

function checkEnabled(request: FastifyRequest, manifest: Manifest): void {
  if (manifest.builtIn) return;
  if (request.session && !(request.extensions ?? []).includes(manifest.id)) {
    throw new AppError("extension_disabled", 403);
  }
}

function hostFor(manifest: Manifest, api: Api): ExtensionHost {
  // Routes take schemas only known at run time, so they are registered without the type provider.
  const scope = api as unknown as FastifyInstance;
  const ext: ExtensionHost = {
    command(id, schemas, handler) {
      const declared = manifest.commands.find((command) => command.id === id);
      if (!declared) throw new Error(`extension ${manifest.id}: command ${id} is not in its manifest`);
      const entry: Dispatch = {
        id,
        extensionId: manifest.id,
        args: schemas.args,
        activity: declared.activity,
        handler: failing(handler),
      };
      dispatch.set(id, entry);
      scope.post(
        `/api/w/:ws/cmd/${id}`,
        {
          schema: {
            body: Type.Object({ args: schemas.args }, { additionalProperties: false }),
            response: { 200: schemas.result },
          } as FastifySchema,
          config: { permission: declared.permission, extension: manifest.id },
        },
        async (request) => {
          checkEnabled(request, manifest);
          const { workspace, member } = contextOf(request);
          const args = (request.body as { args: unknown }).args;
          return inTransaction(workspace.id, member.userId, (t) =>
            current.run({ request, db: t.db }, () => execute(entry, contextOf(request, t.db), args, t.db, null)),
          );
        },
      );
    },

    route(method, path, handler) {
      const declared = manifest.routes.find((route) => route.method === method && route.path === path);
      if (!declared) throw new Error(`extension ${manifest.id}: route ${method} ${path} is not in its manifest`);
      scope.route({
        method,
        url: path,
        config: { permission: declared.permission, extension: manifest.id },
        handler: async (request, reply) => {
          checkEnabled(request, manifest);
          const ctx = contextOf(request);
          return current.run({ request }, () => handler(ctx, request, reply));
        },
      });
    },

    fastify: scope as unknown as RawRoutes,

    async contextFor(request) {
      return contextOf(request as FastifyRequest);
    },

    async run(commandId, args, ctx) {
      const target = dispatch.get(commandId);
      if (!target) throw new AppError("invalid", 400, { command: commandId });
      if (!Value.Check(target.args, args)) throw new AppError("invalid", 400, { command: commandId });
      const store = current.getStore();
      return execute(target, ctx, args, store?.db, store?.command ?? null);
    },

    async attempt(commandId, args, ctx) {
      const db = current.getStore()?.db;
      if (!db) throw new Error("attempt outside a command");
      const outcome = await inSavepoint(db, `attempt_${++savepoints}`, () => ext.run(commandId, args, ctx));
      if (outcome.ok) return { ok: true, result: outcome.value };
      if (outcome.error instanceof AppError) return { ok: false, error: outcome.error };
      throw outcome.error;
    },

    async contextAs(userId) {
      if (manifest.id !== "macros") throw new Error(`extension ${manifest.id}: contextAs is for macros only`);
      const store = current.getStore();
      if (!store?.request.workspace) throw new Error("contextAs outside a request");
      return contextForMember(store.request.workspace, userId, store.db);
    },
  };
  return ext;
}

async function registerAll(scope: Api, builtIn: boolean): Promise<void> {
  for (const entry of extensions) {
    const id = (entry.manifest as { id?: string }).id;
    if (!Value.Check(ManifestSchema, entry.manifest)) {
      throw new Error(`extensions/${id}/manifest.json does not match the manifest schema`);
    }
    if (Boolean(entry.manifest.builtIn) !== builtIn) continue;
    await (entry.module as ServerExtension).register(hostFor(entry.manifest, scope));
  }
}

/** The built-in core extension, in the API's main scope. */
export function registerCore(api: Api): Promise<void> {
  return registerAll(api, true);
}

/** Every other extension, in the extension scope. */
export function registerExtensions(scope: Api): Promise<void> {
  return registerAll(scope, false);
}
