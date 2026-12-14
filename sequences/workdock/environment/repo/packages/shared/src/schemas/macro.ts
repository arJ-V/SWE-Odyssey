import { Type, type Static } from "@sinclair/typebox";
import { Uuid } from "./common.js";

/** One step of a macro: a server command and its arguments. */
export const MacroStep = Type.Object(
  {
    command: Type.String({ pattern: "^[a-z0-9-]+\\.[a-z0-9.-]+$" }),
    args: Type.Record(Type.String(), Type.Unknown()),
  },
  { additionalProperties: false },
);

export const MacroSchema = Type.Object({
  type: Type.Literal("macro"),
  id: Uuid,
  name: Type.String(),
  userId: Uuid,
  shared: Type.Boolean(),
  steps: Type.Array(MacroStep),
});

export type Macro = Static<typeof MacroSchema>;
export type MacroStepT = Static<typeof MacroStep>;
