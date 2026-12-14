// Extension manifests (extensions/<id>/manifest.json) and the API an extension's code is given:
// the server host (`register(ext)`, docs/runbooks/new-extension.md) and the client palette
// (`activate(palette)`, docs/runbooks/new-command.md). ADR 0001 and ADR 0002.
import { Type, type Static, type TSchema } from "@sinclair/typebox";
import type { AppError } from "./errors.js";
import type { Role } from "./roles.js";
import type { Workspace } from "./schemas/workspace.js";
import type { Project } from "./schemas/project.js";
import type { Task, TaskCreate, TaskPatch } from "./schemas/task.js";
import type { Comment, CommentCount, CommentMention, CommentReaction } from "./schemas/comment.js";
import type { ProjectTemplate, TemplateSave, TemplateUpdate } from "./schemas/template.js";
import type { Label } from "./schemas/label.js";
import type { Membership } from "./schemas/member.js";
import type { Macro, MacroStepT } from "./schemas/macro.js";

export const ManifestCommand = Type.Object(
  {
    id: Type.String({ pattern: "^[a-z0-9-]+\\.[a-z0-9.-]+$" }),
    title: Type.String({ minLength: 1 }),
    permission: Type.String(),
    invalidates: Type.Array(Type.String()),
    when: Type.Optional(Type.String()),
    runs: Type.Optional(Type.Union([Type.Literal("server"), Type.Literal("client")])),
    /** Server commands: whether the dispatcher records a successful run in the activity log
     * ("record": the command changes something others can see; "none": it changes nothing, or only
     * the person's own state). docs/adr/0007-activity-log.md. */
    activity: Type.Optional(Type.Union([Type.Literal("record"), Type.Literal("none")])),
  },
  { additionalProperties: false },
);

export const ManifestRoute = Type.Object(
  {
    method: Type.Union(["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => Type.Literal(m))),
    path: Type.String({ pattern: "^/api/w/:ws/ext/" }),
    permission: Type.String(),
  },
  { additionalProperties: false },
);

export const ManifestSchema = Type.Object(
  {
    id: Type.String({ pattern: "^[a-z0-9-]+$" }),
    name: Type.String({ minLength: 1 }),
    version: Type.String({ pattern: "^\\d+\\.\\d+\\.\\d+$" }),
    description: Type.Optional(Type.String()),
    builtIn: Type.Optional(Type.Boolean()),
    commands: Type.Array(ManifestCommand),
    routes: Type.Array(ManifestRoute),
  },
  { additionalProperties: false },
);

export type Manifest = Static<typeof ManifestSchema>;
export type ManifestCommandT = Static<typeof ManifestCommand>;

// --- the server side: what `register(ext)` receives ------------------------------------------

export interface Member {
  userId: string;
  role: Role;
}

/** A person a comment mentions, as the comments area stores them. */
export type MentionInput = Pick<CommentMention, "userId" | "handle">;

/** The data API, bound to the context's workspace and member. */
export interface DataApi {
  projects: {
    list(status?: "active" | "archived"): Promise<Project[]>;
    get(projectId: string): Promise<Project | null>;
    rename(projectId: string, name: string): Promise<Project>;
    archive(projectId: string): Promise<Project>;
    restore(projectId: string): Promise<Project>;
  };
  tasks: {
    list(projectId: string): Promise<Task[]>;
    listAll(): Promise<Task[]>;
    assignedTo(userId: string): Promise<Task[]>;
    get(taskId: string): Promise<Task | null>;
    create(projectId: string, input: TaskCreate): Promise<Task>;
    update(taskId: string, patch: TaskPatch): Promise<Task | null>;
    doneSince(since: string): Promise<Task[]>;
  };
  labels: {
    list(): Promise<Label[]>;
    get(labelId: string): Promise<Label | null>;
    /** Without a colour, the label gets the next house colour. */
    create(name: string, color?: string): Promise<Label>;
    delete(labelId: string): Promise<boolean>;
    attach(taskId: string, labelId: string): Promise<void>;
    detach(taskId: string, labelId: string): Promise<void>;
    purge(): Promise<number>;
  };
  members: {
    list(): Promise<Membership[]>;
    get(userId: string): Promise<Membership | null>;
    setRole(userId: string, role: Role): Promise<Membership | null>;
  };
  macros: {
    list(): Promise<Macro[]>;
    get(macroId: string): Promise<Macro | null>;
    save(name: string, steps: MacroStepT[]): Promise<Macro>;
    share(macroId: string, shared: boolean): Promise<Macro | null>;
    delete(macroId: string): Promise<boolean>;
  };
  /** Task discussion (the comments extension). A deleted comment is still listed and read, without
   * its text. Writes take the people the text mentions, already matched to members. */
  comments: {
    list(taskId: string): Promise<Comment[]>;
    get(commentId: string): Promise<Comment | null>;
    counts(projectId: string): Promise<CommentCount[]>;
    /** The newest comments that mention the person, deleted ones left out. */
    mentioning(userId: string, limit?: number): Promise<Comment[]>;
    add(taskId: string, projectId: string, body: string, mentions: MentionInput[]): Promise<Comment>;
    edit(commentId: string, body: string, mentions: MentionInput[]): Promise<Comment | null>;
    remove(commentId: string): Promise<Comment | null>;
    /** Gives or takes back the person's reaction; null when there is no such comment, or it is deleted. */
    react(commentId: string, reaction: CommentReaction, on: boolean): Promise<Comment | null>;
  };
  /** Project templates (the templates extension). `createProject` makes an empty active project;
   * a template's tasks are made by running core.task.create, like any other task. */
  templates: {
    list(): Promise<ProjectTemplate[]>;
    get(templateId: string): Promise<ProjectTemplate | null>;
    save(input: TemplateSave): Promise<ProjectTemplate>;
    update(templateId: string, change: Omit<TemplateUpdate, "templateId">): Promise<ProjectTemplate | null>;
    remove(templateId: string): Promise<boolean>;
    markUsed(templateId: string): Promise<void>;
    createProject(key: string, name: string): Promise<Project>;
  };
  flags: {
    isOn(flag: string): Promise<boolean>;
  };
}

export interface CommandCtx {
  workspace: Workspace;
  member: Member;
  data: DataApi;
}

/** The parts of a Fastify request and reply raw routes use. */
export interface RawRequest {
  params: unknown;
  query: unknown;
  body: unknown;
  headers: Record<string, string | string[] | undefined>;
}
export interface RawReply {
  code(status: number): RawReply;
  header(name: string, value: string): RawReply;
  send(payload?: unknown): RawReply;
}
type RawHandler = (request: RawRequest, reply: RawReply) => Promise<unknown>;
type RawOptions = { config?: { permission?: string; public?: boolean } };
export interface RawRoutes {
  get(path: string, options: RawOptions, handler: RawHandler): unknown;
  post(path: string, options: RawOptions, handler: RawHandler): unknown;
  put(path: string, options: RawOptions, handler: RawHandler): unknown;
  patch(path: string, options: RawOptions, handler: RawHandler): unknown;
  delete(path: string, options: RawOptions, handler: RawHandler): unknown;
}

export type Attempt = { ok: true; result: unknown } | { ok: false; error: AppError };

export interface ExtensionHost {
  /** Registers POST /api/w/:ws/cmd/<id> and adds the command to the dispatch table. */
  command<A extends TSchema, R extends TSchema>(
    id: string,
    schemas: { args: A; result: R },
    handler: (ctx: CommandCtx, args: Static<A>) => Promise<Static<R>>,
  ): void;
  /** A route the manifest declares under /api/w/:ws/ext/<id>/. */
  route(
    method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
    path: string,
    handler: (ctx: CommandCtx, request: RawRequest, reply: RawReply) => Promise<unknown>,
  ): void;
  /** The raw scoped instance, for streaming. */
  fastify: RawRoutes;
  /** The ctx of a raw route's request. */
  contextFor(request: RawRequest): Promise<CommandCtx>;
  /** Runs another command as part of this one, with this ctx. A failure of that command (an error
   * it throws) fails the whole command that called it: the transaction they share can no longer
   * commit, so the caller answers 409 `rolled_back` even if it catches the error. */
  run(commandId: string, args: unknown, ctx: CommandCtx): Promise<unknown>;
  /** Runs another command like `run`, but its failure undoes only its own work and is returned
   * instead of failing the caller: `{ ok: false, error }` with the AppError it threw. */
  attempt(commandId: string, args: unknown, ctx: CommandCtx): Promise<Attempt>;
  /** A ctx for another member of the workspace (macros only). */
  contextAs(userId: string): Promise<CommandCtx>;
}

export interface ServerExtension {
  register(ext: ExtensionHost): void | Promise<void>;
}

// --- the client side: what `activate(palette)` receives ---------------------------------------

export interface RunContext {
  /** The current workspace slug. */
  ws: string;
  /** The open project, if a project page is open. */
  project: Project | null;
  /** Runs this command on the server (POST /api/w/:ws/cmd/<id>) and refreshes what it invalidates. */
  server(args: Record<string, unknown>): Promise<unknown>;
  /** GET through the app's HTTP layer. */
  get<T = unknown>(path: string): Promise<T>;
  prompt(label: string, initial?: string): Promise<string | null>;
  choose(label: string, options: string[]): Promise<number | null>;
  toast(message: string): void;
  navigate(path: string): void;
  download(path: string): void;
}

export interface PaletteApi {
  register(commandId: string, command: { run(c: RunContext): Promise<void> }): void;
}

export interface ClientExtension {
  activate(palette: PaletteApi): void;
}

export interface RegistryEntry<M> {
  manifest: Manifest;
  module: M;
}
