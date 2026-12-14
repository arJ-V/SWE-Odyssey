import { Type, type Static } from "@sinclair/typebox";
import { Uuid } from "./common.js";

export const LabelSchema = Type.Object({
  type: Type.Literal("label"),
  id: Uuid,
  name: Type.String(),
  color: Type.String(),
});

export type Label = Static<typeof LabelSchema>;
