import { ActivityEventSchema, ActivityQuery, Type } from "@workdock/shared";
import type { Api } from "../app.js";
import { tenantOf } from "../extensions/context.js";
import * as activity from "../repos/activity.js";

export default async function activityRoutes(api: Api) {
  // The workspace's activity, newest first (docs/adr/0007-activity-log.md).
  api.get(
    "/api/w/:ws/activity",
    {
      schema: { querystring: ActivityQuery, response: { 200: Type.Array(ActivityEventSchema) } },
      config: { permission: "activity.read" },
    },
    async (request) => activity.list(tenantOf(request), request.query),
  );
}
