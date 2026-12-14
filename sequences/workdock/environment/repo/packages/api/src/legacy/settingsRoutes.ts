// The settings API of the original settings page (/settings): values per workspace slug, as text.
// Readable by members of the workspace; only owners and admins may save. Each saved value that
// changed is recorded in the activity log as it is stored (entity legacy_setting, the key, the text
// before and after).
import { AppError, Type } from "@workdock/shared";
import type { Api } from "../app.js";
import type { Session } from "../db/sessions.js";
import { readSettings, writeSettings } from "../db/legacySettings.js";
import { tenant, workspaceBySlug } from "../db/tenant.js";
import * as activity from "../repos/activity.js";

const Query = Type.Object({ workspace: Type.String() });
const Body = Type.Object({ workspace: Type.String(), settings: Type.Record(Type.String(), Type.String()) });

async function access(session: Session | null, slug: string) {
  if (!session) throw new AppError("unauthenticated", 401);
  const workspace = await workspaceBySlug(slug);
  const entry = workspace ? session.context[workspace.id] : undefined;
  if (!workspace || !entry) throw new AppError("not_found", 404);
  return { workspace, entry };
}

function isWorkspaceAdmin(role: string): boolean {
  return role === "owner" || role === "admin";
}

export default async function legacySettingsRoutes(app: Api) {
  app.get("/api/v1/settings", { schema: { querystring: Query }, config: { public: true } }, async (request) => {
    await access(request.session, request.query.workspace);
    return { workspace: request.query.workspace, settings: await readSettings(request.query.workspace) };
  });

  app.put("/api/v1/settings", { schema: { body: Body }, config: { public: true } }, async (request) => {
    const { workspace, entry } = await access(request.session, request.body.workspace);
    if (!isWorkspaceAdmin(entry.role)) throw new AppError("forbidden", 403);
    const before = await readSettings(workspace.slug);
    await writeSettings(workspace.slug, request.body.settings);
    const t = tenant(workspace.id, request.session!.userId);
    for (const [key, value] of Object.entries(request.body.settings)) {
      if (before[key] === value) continue;
      await activity.record(t, { actorId: t.userId, action: "legacy_settings.save", entity: "legacy_setting",
        entityId: workspace.slug, key, before: before[key] ?? null, after: value });
    }
    return { workspace: request.body.workspace, settings: await readSettings(request.body.workspace) };
  });
}
