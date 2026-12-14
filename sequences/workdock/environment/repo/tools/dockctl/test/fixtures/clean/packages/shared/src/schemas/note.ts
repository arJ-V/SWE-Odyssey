import { Type } from "@sinclair/typebox";

export const NoteSchema = Type.Object({
  type: Type.Literal("note"),
  id: Type.String(),
  text: Type.String(),
});

export const NoteAddArgs = Type.Object({ text: Type.String() });
