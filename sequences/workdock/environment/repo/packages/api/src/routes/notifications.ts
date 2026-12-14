// The Inbox (docs/adr/0012-notifications.md): a person's notifications in a workspace, what they
// choose to hear about, and the projects they watch. Everything here is the person's own: nobody
// reads another person's Inbox, and none of it is in the activity log (it changes nothing anyone
// else sees). Kinds that belong to an extension (mentions and comments: comments) are left out
// while that extension is off for the request, and are there again when it is on.
import {
  AppError,
  NOTIFICATION_KIND_EXTENSION,
  NOTIFICATION_KINDS,
  NotificationCountSchema,
  NotificationListQuery,
  NotificationPreferencesBody,
  NotificationPreferencesSchema,
  NotificationReadBody,
  NotificationSchema,
  ProjectWatchSchema,
  Type,
  WatchParams,
  kindsOf,
  type NotificationCount,
  type NotificationKind,
  type NotificationPreferences,
  type Project,
  type ProjectWatch,
} from "@workdock/shared";
import type { FastifyRequest } from "fastify";
import type { Api } from "../app.js";
import type { TenantCtx } from "../db/tenant.js";
import { tenantOf } from "../extensions/context.js";
import * as notifications from "../repos/notifications.js";
import * as projects from "../repos/projects.js";
import * as watchers from "../repos/watchers.js";

const IdParams = Type.Object({ ws: Type.String(), id: Type.String({ pattern: "^[0-9]+$" }) });

/** The kinds not shown to this request: their extension is off for it. */
function hiddenKinds(request: FastifyRequest): NotificationKind[] {
  const on = request.extensions ?? [];
  return NOTIFICATION_KINDS.filter((kind) => {
    const owner = NOTIFICATION_KIND_EXTENSION[kind];
    return owner !== undefined && !on.includes(owner);
  });
}

async function countOf(t: TenantCtx, request: FastifyRequest): Promise<NotificationCount> {
  const { unread, latestId } = await notifications.count(t, t.userId, hiddenKinds(request));
  return { type: "notification_count", id: request.workspace!.slug, unread, latestId };
}

async function preferencesOf(t: TenantCtx, slug: string, change?: Parameters<typeof notifications.savePreferences>[2]): Promise<NotificationPreferences> {
  const saved = change ? await notifications.savePreferences(t, t.userId, change) : await notifications.preferences(t, t.userId);
  return { type: "notification_preferences", id: slug, ...saved };
}

async function watchOf(t: TenantCtx, project: Project): Promise<ProjectWatch> {
  const { watching, watchers: count } = await watchers.state(t, project.id, t.userId);
  return { type: "project_watch", id: project.id, projectKey: project.key, projectName: project.name, watching, watchers: count };
}

async function projectOf(t: TenantCtx, projectId: string): Promise<Project> {
  const project = await projects.get(t, projectId);
  if (!project || project.id !== projectId) throw new AppError("not_found", 404);
  return project;
}

export default async function notificationRoutes(api: Api) {
  // The person's notifications, newest first.
  api.get(
    "/api/w/:ws/notifications",
    {
      schema: { querystring: NotificationListQuery, response: { 200: Type.Array(NotificationSchema) } },
      config: { permission: "workspace.read" },
    },
    async (request) => {
      const t = tenantOf(request);
      const { unread, kinds, before, limit } = request.query;
      return notifications.list(t, t.userId, { unread, kinds: kindsOf(kinds), before, limit, hidden: hiddenKinds(request) });
    },
  );

  // How many are unread (the Inbox button polls this, not the list).
  api.get(
    "/api/w/:ws/notifications/count",
    { schema: { response: { 200: NotificationCountSchema } }, config: { permission: "workspace.read" } },
    async (request) => countOf(tenantOf(request), request),
  );

  // Marks notifications read: `ids`, or everything up to `upTo` (the newest one the person saw).
  api.post(
    "/api/w/:ws/notifications/read",
    {
      schema: { body: NotificationReadBody, response: { 200: NotificationCountSchema } },
      config: { permission: "workspace.read" },
    },
    async (request) => {
      const t = tenantOf(request);
      const { ids, upTo } = request.body;
      if (!ids && !upTo) throw new AppError("invalid", 400, { field: "ids" });
      await notifications.markRead(t, t.userId, { ids, upTo }, hiddenKinds(request));
      return countOf(t, request);
    },
  );

  // Marks one notification unread again.
  api.post(
    "/api/w/:ws/notifications/:id/unread",
    { schema: { params: IdParams, response: { 200: NotificationCountSchema } }, config: { permission: "workspace.read" } },
    async (request) => {
      const t = tenantOf(request);
      if (!(await notifications.markUnread(t, t.userId, request.params.id))) throw new AppError("not_found", 404);
      return countOf(t, request);
    },
  );

  api.get(
    "/api/w/:ws/notifications/preferences",
    { schema: { response: { 200: NotificationPreferencesSchema } }, config: { permission: "workspace.read" } },
    async (request) => preferencesOf(tenantOf(request), request.workspace!.slug),
  );

  // Changes the digest setting or the muted kinds; what the body leaves out stays as it was.
  api.patch(
    "/api/w/:ws/notifications/preferences",
    {
      schema: { body: NotificationPreferencesBody, response: { 200: NotificationPreferencesSchema } },
      config: { permission: "workspace.read" },
    },
    async (request) => {
      if (request.body.digest === undefined && request.body.muted === undefined) {
        throw new AppError("invalid", 400, { field: "digest" });
      }
      return preferencesOf(tenantOf(request), request.workspace!.slug, request.body);
    },
  );

  // The projects the person watches, most recently watched first (archived ones included).
  api.get(
    "/api/w/:ws/watching",
    { schema: { response: { 200: Type.Array(ProjectWatchSchema) } }, config: { permission: "projects.read" } },
    async (request) => {
      const t = tenantOf(request);
      const out: ProjectWatch[] = [];
      for (const { projectId, watchers: count } of await watchers.watchedBy(t, t.userId)) {
        const project = await projects.get(t, projectId);
        if (project) {
          out.push({ type: "project_watch", id: project.id, projectKey: project.key, projectName: project.name, watching: true, watchers: count });
        }
      }
      return out;
    },
  );

  api.get(
    "/api/w/:ws/projects/:projectId/watch",
    { schema: { params: WatchParams, response: { 200: ProjectWatchSchema } }, config: { permission: "projects.read" } },
    async (request) => {
      const t = tenantOf(request);
      return watchOf(t, await projectOf(t, request.params.projectId));
    },
  );

  // Watch a project: hear when someone else archives or restores it.
  api.put(
    "/api/w/:ws/projects/:projectId/watch",
    { schema: { params: WatchParams, response: { 200: ProjectWatchSchema } }, config: { permission: "projects.read" } },
    async (request) => {
      const t = tenantOf(request);
      const project = await projectOf(t, request.params.projectId);
      await watchers.watch(t, project.id, t.userId);
      return watchOf(t, project);
    },
  );

  api.delete(
    "/api/w/:ws/projects/:projectId/watch",
    { schema: { params: WatchParams, response: { 200: ProjectWatchSchema } }, config: { permission: "projects.read" } },
    async (request) => {
      const t = tenantOf(request);
      const project = await projectOf(t, request.params.projectId);
      await watchers.unwatch(t, project.id, t.userId);
      return watchOf(t, project);
    },
  );
}
