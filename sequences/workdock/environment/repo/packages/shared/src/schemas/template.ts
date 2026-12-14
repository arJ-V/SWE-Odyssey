// Project templates (the templates extension, docs/adr/0011-comments-and-templates.md): a saved
// list of tasks, with the labels each gets, that a new project or an existing one is filled from.
// Templates belong to the workspace; anyone who may manage them may change any of them.
import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Timestamp, Uuid } from "./common.js";

/** A project key, as projects take it: a capital letter, then one to nine capitals or digits. */
export const ProjectKey = Type.String({ pattern: "^[A-Z][A-Z0-9]{1,9}$" });

/** A label name in a template: the label is found by name when the template is used, and made if
 * the workspace has none by that name. Stored trimmed and lower case, as label names are. */
export const TemplateLabelName = Type.String({ minLength: 1, maxLength: 40, pattern: "^[^#]+$" });

/** One task of a template. */
export const TemplateTaskSchema = Type.Object(
  {
    title: Type.String({ minLength: 1, maxLength: 200 }),
    /** Labels the task gets, by name. */
    labels: Type.Array(TemplateLabelName, { maxItems: 10 }),
    /** Whether the task is assigned to the person who uses the template. */
    assignToRunner: Type.Boolean(),
  },
  { additionalProperties: false },
);

/** A project template. */
export const ProjectTemplateSchema = Type.Object({
  type: Type.Literal("project_template"),
  id: Uuid,
  name: Type.String(),
  description: Type.String(),
  /** The key offered for a project made from the template; null: derived from the project's name. */
  suggestedKey: Nullable(Type.String()),
  /** The tasks, in the order they are made. */
  tasks: Type.Array(TemplateTaskSchema),
  createdBy: Uuid,
  /** The current display name of the person who made the template. */
  creatorName: Type.String(),
  createdAt: Timestamp,
  updatedAt: Timestamp,
  /** How many projects have been made or filled from the template. */
  useCount: Type.Integer({ minimum: 0 }),
  lastUsedAt: Nullable(Timestamp),
});

const TemplateName = Type.String({ minLength: 1, maxLength: 80 });
const TemplateDescription = Type.String({ maxLength: 500 });
const TemplateTasks = Type.Array(TemplateTaskSchema, { minItems: 1, maxItems: 100 });

export const TemplateSaveArgs = Type.Object(
  {
    name: TemplateName,
    description: Type.Optional(TemplateDescription),
    suggestedKey: Type.Optional(Nullable(ProjectKey)),
    tasks: TemplateTasks,
  },
  { additionalProperties: false },
);

/** A change to a template: the fields given replace the stored ones; `tasks` replaces all of them. */
export const TemplateUpdateArgs = Type.Object(
  {
    templateId: Uuid,
    name: Type.Optional(TemplateName),
    description: Type.Optional(TemplateDescription),
    suggestedKey: Type.Optional(Nullable(ProjectKey)),
    tasks: Type.Optional(TemplateTasks),
  },
  { additionalProperties: false },
);

/** A template made from a project's tasks: its open ones, or all of them with `includeDone`. */
export const TemplateCaptureArgs = Type.Object(
  { projectId: Uuid, name: TemplateName, includeDone: Type.Optional(Type.Boolean()) },
  { additionalProperties: false },
);

/** A new project made from a template. */
export const TemplateApplyArgs = Type.Object(
  { templateId: Uuid, key: ProjectKey, name: Type.String({ minLength: 1, maxLength: 120 }) },
  { additionalProperties: false },
);

/** A template's tasks added to an existing, active project. */
export const TemplateAddArgs = Type.Object({ templateId: Uuid, projectId: Uuid }, { additionalProperties: false });

export const TemplateArgs = Type.Object({ templateId: Uuid }, { additionalProperties: false });

/**
 * A template as a file, to carry it to another workspace: what `GET .../templates/:templateId/export`
 * answers and `templates.import` takes. Labels travel by name; nothing in it names this workspace.
 */
export const TemplateDocumentSchema = Type.Object(
  {
    format: Type.Literal("workdock.project-template"),
    version: Type.Literal(1),
    name: TemplateName,
    description: TemplateDescription,
    suggestedKey: Nullable(ProjectKey),
    tasks: TemplateTasks,
  },
  { additionalProperties: false },
);

/** A template made from a file; a name the workspace already has gets " (imported)" after it. */
export const TemplateImportArgs = Type.Object({ document: TemplateDocumentSchema }, { additionalProperties: false });

export type ProjectTemplate = Static<typeof ProjectTemplateSchema>;
export type TemplateTask = Static<typeof TemplateTaskSchema>;
export type TemplateSave = Static<typeof TemplateSaveArgs>;
export type TemplateUpdate = Static<typeof TemplateUpdateArgs>;
export type TemplateDocument = Static<typeof TemplateDocumentSchema>;
