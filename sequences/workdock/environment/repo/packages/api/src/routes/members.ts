import { AppError, MembershipSchema, RoleChangeBody, Type, rank } from "@workdock/shared";
import type { Api } from "../app.js";
import { inTransaction } from "../db/tenant.js";
import { tenantOf } from "../extensions/context.js";
import * as activity from "../repos/activity.js";
import * as members from "../repos/members.js";

const Params = Type.Object({ ws: Type.String(), userId: Type.String({ format: "uuid" }) });

export default async function memberRoutes(api: Api) {
  api.get(
    "/api/w/:ws/members",
    { schema: { response: { 200: Type.Array(MembershipSchema) } }, config: { permission: "members.read" } },
    async (request) => members.list(tenantOf(request)),
  );

  // A manager may give roles up to their own rank, to people not above it.
  api.patch(
    "/api/w/:ws/members/:userId",
    {
      schema: { params: Params, body: RoleChangeBody, response: { 200: MembershipSchema } },
      config: { permission: "members.manage" },
    },
    async (request) => {
      const { workspaceId, userId } = tenantOf(request);
      return inTransaction(workspaceId, userId, async (ctx) => {
        const target = await members.get(ctx, request.params.userId);
        if (!target) throw new AppError("not_found", 404);
        const own = rank(request.member!.role);
        if (rank(request.body.role) > own || rank(target.role) > own) throw new AppError("forbidden", 403);
        const changed = (await members.setRole(ctx, target.userId, request.body.role))!;
        if (changed.role !== target.role) {
          await activity.record(ctx, { actorId: userId, action: "members.role", entity: "membership", entityId: target.id,
            before: { role: target.role }, after: { role: changed.role }, detail: { userId: target.userId } });
        }
        return changed;
      });
    },
  );
}
