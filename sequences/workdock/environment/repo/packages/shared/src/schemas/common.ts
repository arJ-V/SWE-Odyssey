// Building blocks of the entity and body schemas (ADR 0006). Every entity carries `type` (a
// string literal) and `id` (ADR 0004).
import { Type, type TSchema } from "@sinclair/typebox";

export const Uuid = Type.String({ format: "uuid" });
export const Timestamp = Type.String();

export function Nullable<T extends TSchema>(schema: T) {
  return Type.Union([schema, Type.Null()]);
}

export const ErrorBody = Type.Object({ error: Type.String() }, { additionalProperties: true });

export const WorkspaceParams = Type.Object({ ws: Type.String() });

export const Deleted = Type.Object({ deleted: Type.Boolean() });
