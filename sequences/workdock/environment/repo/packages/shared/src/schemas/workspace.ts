import { Type, type Static } from "@sinclair/typebox";
import { Uuid } from "./common.js";

export const WorkspaceSchema = Type.Object({
  type: Type.Literal("workspace"),
  id: Uuid,
  slug: Type.String(),
  name: Type.String(),
});

export type Workspace = Static<typeof WorkspaceSchema>;
