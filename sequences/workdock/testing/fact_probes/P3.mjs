// P3: Fastify 5's default Ajv: removeAdditional with additionalProperties false, coerceTypes
// "array", useDefaults; a value outside a union of literals fails validation (our handler: 400 invalid).
import Fastify from "fastify";
import { Type } from "@sinclair/typebox";
import { checks } from "./_check.mjs";

const c = checks("P3");
const app = Fastify();
app.setErrorHandler((error, request, reply) =>
  error.validation ? reply.code(400).send({ error: "invalid" }) : reply.code(500).send({ error: "internal" }));
const Body = Type.Object(
  { title: Type.String(), state: Type.Optional(Type.Union([Type.Literal("open"), Type.Literal("done")])),
    priority: Type.Integer({ default: 3 }) },
  { additionalProperties: false },
);
app.post("/t", { schema: { body: Body } }, async (request) => request.body);
app.get("/q", { schema: { querystring: Type.Object({ n: Type.Integer(), ids: Type.Array(Type.String()) }) } },
  async (request) => request.query);
let r = await app.inject({ method: "POST", url: "/t", payload: { title: "a", extra: 1 } });
c.check(r.statusCode === 200 && r.json().extra === undefined, `extra property removed, not refused: ${r.body}`);
c.check(r.json().priority === 3, `default filled in: ${r.body}`);
r = await app.inject({ method: "POST", url: "/t", payload: { title: "a", state: "closed" } });
c.check(r.statusCode === 400 && r.body === '{"error":"invalid"}', `bad literal: ${r.statusCode} ${r.body}`);
r = await app.inject({ url: "/q?n=7&ids=one" });
c.check(r.statusCode === 200 && r.json().n === 7 && Array.isArray(r.json().ids), `coerced: ${r.body}`);
c.done();
