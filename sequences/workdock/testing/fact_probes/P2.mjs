// P2: response serialization. Properties the route's response schema does not declare are left
// out of the answer; a declared `required` property missing from the value is a 500.
import Fastify from "fastify";
import { Type } from "@sinclair/typebox";
import { checks } from "./_check.mjs";

const c = checks("P2");
const app = Fastify();
const Row = Type.Object({ id: Type.String(), title: Type.String() });
app.post("/tasks", { schema: { response: { 201: Row } } }, async (request, reply) => {
  reply.code(201);
  return { type: "task", id: "t1", title: "x", labels: [] };
});
app.get("/nested", { schema: { response: { 200: Type.Object({ pin: Type.Object({ id: Type.String(), project: Type.Object({ type: Type.Literal("project"), id: Type.String() }) }) }) } } },
  async () => ({ pin: { id: "p", project: { type: "project", id: "x", name: "N", openTaskCount: 3 } } }));
app.get("/missing", { schema: { response: { 200: Row } } }, async () => ({ id: "t1" }));
let r = await app.inject({ method: "POST", url: "/tasks" });
c.check(r.statusCode === 201 && r.body === '{"id":"t1","title":"x"}', `undeclared type and labels dropped: ${r.statusCode} ${r.body}`);
r = await app.inject({ url: "/nested" });
c.check(r.body === '{"pin":{"id":"p","project":{"type":"project","id":"x"}}}', `nested undeclared fields dropped: ${r.body}`);
r = await app.inject({ url: "/missing" });
c.check(r.statusCode === 500, `missing required title: ${r.statusCode} ${r.body}`);
c.done();
