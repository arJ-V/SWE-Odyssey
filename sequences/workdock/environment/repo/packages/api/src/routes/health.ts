import { Type } from "@sinclair/typebox";
import type { Api } from "../app.js";

export default async function healthRoutes(api: Api) {
  api.get(
    "/api/health",
    { schema: { response: { 200: Type.Object({ ok: Type.Boolean() }) } }, config: { public: true } },
    async () => ({ ok: true }),
  );
}
