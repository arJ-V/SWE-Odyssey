// House errors on the wire (C3): {"error": "<code>", ...extra}, with the codes of
// packages/shared/src/errors.ts. Validation failures are 400 invalid.
import type { FastifyError, FastifyReply, FastifyRequest } from "fastify";
import { AppError } from "@workdock/shared";

export function errorHandler(error: FastifyError | AppError, request: FastifyRequest, reply: FastifyReply) {
  if (error instanceof AppError) {
    return reply.code(error.status).send(error.toJSON());
  }
  const fastifyError = error as FastifyError;
  if (fastifyError.validation || (fastifyError.code ?? "").startsWith("FST_ERR_CTP_")) {
    return reply.code(400).send({ error: "invalid" });
  }
  if (fastifyError.statusCode && fastifyError.statusCode < 500) {
    return reply.code(fastifyError.statusCode).send({ error: "invalid" });
  }
  request.log.error({ err: error }, "request failed");
  return reply.code(500).send({ error: "internal" });
}

export function notFound(request: FastifyRequest, reply: FastifyReply) {
  return reply.code(404).send({ error: "not_found" });
}
