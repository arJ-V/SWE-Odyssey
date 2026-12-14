import { SearchQuery, SearchResultsSchema } from "@workdock/shared";
import type { Api } from "../app.js";
import { tenantOf } from "../extensions/context.js";
import { search } from "../search/service.js";

export default async function searchRoutes(api: Api) {
  // Projects, tasks, comments and templates of the workspace that match a query, best first
  // (docs/adr/0013-search.md). What is shown follows the request's access: a switched-off
  // extension's data is not found, nor are archived projects unless asked for.
  api.get(
    "/api/w/:ws/search",
    {
      schema: { querystring: SearchQuery, response: { 200: SearchResultsSchema } },
      config: { permission: "projects.read" },
    },
    async (request) => search(tenantOf(request), request.extensions ?? [], request.query),
  );
}
