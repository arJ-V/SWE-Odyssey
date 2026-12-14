// What extension code works with: `ctx = { workspace, member, data }`, the data API bound to the
// request's TenantCtx. Every extension gets the whole data API.
import type { FastifyRequest } from "fastify";
import { AppError, type CommandCtx, type DataApi, type Member, type Workspace } from "@workdock/shared";
import type { Queryable } from "../db/pool.js";
import { tenant, type TenantCtx } from "../db/tenant.js";
import * as flags from "../repos/flags.js";
import * as labels from "../repos/labels.js";
import * as macros from "../repos/macros.js";
import * as members from "../repos/members.js";
import * as projects from "../repos/projects.js";
import * as tasks from "../repos/tasks.js";

// The areas of extensions that keep tables of their own (docs/adr/0011-comments-and-templates.md).
import * as comments from "../repos/comments.js";
import * as templates from "../repos/templates.js";

/** The TenantCtx of a signed-in request under /api/w/:ws. */
export function tenantOf(request: FastifyRequest, db?: Queryable): TenantCtx {
  if (!request.session) throw new AppError("unauthenticated", 401);
  if (!request.workspace || !request.member) throw new AppError("not_found", 404);
  return tenant(request.workspace.id, request.member.userId, db);
}

export function dataApi(t: TenantCtx): DataApi {
  return {
    projects: {
      list: (status) => projects.list(t, status),
      get: (id) => projects.get(t, id),
      rename: (id, name) => projects.rename(t, id, name),
      archive: (id) => projects.archive(t, id),
      restore: (id) => projects.restore(t, id),
    },
    tasks: {
      list: (projectId) => tasks.list(t, projectId),
      listAll: () => tasks.listAll(t),
      assignedTo: (userId) => tasks.assignedTo(t, userId),
      get: (id) => tasks.get(t, id),
      create: (projectId, input) => tasks.create(t, projectId, input),
      update: (id, patch) => tasks.update(t, id, patch),
      doneSince: (since) => tasks.doneSince(t, since),
    },
    labels: {
      list: () => labels.list(t),
      get: (id) => labels.get(t, id),
      create: (name, color) => labels.create(t, name, color),
      delete: (id) => labels.remove(t, id),
      attach: (taskId, labelId) => labels.attach(t, taskId, labelId),
      detach: (taskId, labelId) => labels.detach(t, taskId, labelId),
      purge: () => labels.purge(t),
    },
    members: {
      list: () => members.list(t),
      get: (userId) => members.get(t, userId),
      setRole: (userId, role) => members.setRole(t, userId, role),
    },
    macros: {
      list: () => macros.list(t),
      get: (id) => macros.get(t, id),
      save: (name, steps) => macros.save(t, name, steps),
      share: (id, shared) => macros.share(t, id, shared),
      delete: (id) => macros.remove(t, id),
    },
    comments: {
      list: (taskId) => comments.list(t, taskId),
      get: (id) => comments.get(t, id),
      counts: (projectId) => comments.counts(t, projectId),
      mentioning: (userId, limit) => comments.mentioning(t, userId, limit),
      add: (taskId, projectId, body, mentions) => comments.add(t, taskId, projectId, body, mentions),
      edit: (id, body, mentions) => comments.edit(t, id, body, mentions),
      remove: (id) => comments.remove(t, id),
      react: (id, reaction, on) => comments.react(t, id, reaction, on),
    },
    templates: {
      list: () => templates.list(t),
      get: (id) => templates.get(t, id),
      save: (input) => templates.save(t, input),
      update: (id, change) => templates.update(t, id, change),
      remove: (id) => templates.remove(t, id),
      markUsed: (id) => templates.markUsed(t, id),
      createProject: (key, name) => projects.create(t, key, name),
    },
    flags: {
      isOn: (flag) => flags.isOn(t, flag),
    },
  };
}

export function makeCtx(workspace: Workspace, member: Member, db?: Queryable): CommandCtx {
  return { workspace, member, data: dataApi(tenant(workspace.id, member.userId, db)) };
}

/** The ctx of a signed-in request under /api/w/:ws. */
export function contextOf(request: FastifyRequest, db?: Queryable): CommandCtx {
  tenantOf(request);
  return makeCtx(request.workspace!, request.member!, db);
}

/** The ctx of another member of the request's workspace. */
export async function contextForMember(workspace: Workspace, userId: string, db?: Queryable): Promise<CommandCtx> {
  const membership = await members.get(tenant(workspace.id, userId, db), userId);
  if (!membership) throw new AppError("not_found", 404);
  return makeCtx(workspace, { userId, role: membership.role }, db);
}
