import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Timestamp, Uuid } from "./common.js";

export const ProjectStatus = Type.Union([Type.Literal("active"), Type.Literal("archived")]);

export const ProjectSchema = Type.Object({
  type: Type.Literal("project"),
  id: Uuid,
  key: Type.String(),
  name: Type.String(),
  status: ProjectStatus,
  openTaskCount: Type.Integer(),
  archivedAt: Nullable(Timestamp),
  archivedBy: Nullable(Uuid),
});

export const ProjectListQuery = Type.Object({
  status: Type.Optional(ProjectStatus),
});

export const ProjectArgs = Type.Object({ projectId: Uuid }, { additionalProperties: false });

export type Project = Static<typeof ProjectSchema>;
