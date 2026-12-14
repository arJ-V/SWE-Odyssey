// Directory sign-in and sign-out. The session stores the person's access per workspace: their role
// and the extensions switched off there.
import { AppError, MeSchema, SignInBody } from "@workdock/shared";
import type { Api } from "../app.js";
import { createSession, deleteSession, loadSession, userByEmail } from "../db/sessions.js";
import { SESSION_COOKIE } from "../auth/session.js";
import { meOf } from "./me.js";

export default async function sessionRoutes(api: Api) {
  api.post(
    "/api/session",
    { schema: { body: SignInBody, response: { 201: MeSchema } }, config: { public: true } },
    async (request, reply) => {
      const user = await userByEmail(request.body.email);
      if (!user) throw new AppError("unauthenticated", 401);
      const token = await createSession(user.id);
      const session = await loadSession(token);
      if (!session) throw new AppError("unauthenticated", 401);
      reply.setCookie(SESSION_COOKIE, token, { path: "/", httpOnly: true, sameSite: "lax" });
      reply.code(201);
      return meOf(session);
    },
  );

  api.delete("/api/session", { config: { public: true } }, async (request, reply) => {
    if (request.sessionToken) await deleteSession(request.sessionToken);
    reply.clearCookie(SESSION_COOKIE, { path: "/" });
    return reply.code(204).send();
  });
}
