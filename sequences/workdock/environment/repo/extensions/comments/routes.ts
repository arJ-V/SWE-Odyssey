// The comments extension's reads (manifest "routes"): a task's thread, a project's counts for the
// task list's badges, and the comments that mention the person asking. Answers are entities
// (`type` and `id`), so the client's cache keeps one copy of each comment.
import {
  AppError,
  type CommandCtx,
  type Comment,
  type CommentMentioned,
  type ExtensionHost,
  type Project,
  type Task,
} from "@workdock/shared";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const MENTIONS_DEFAULT = 30;
const MENTIONS_MAX = 100;

/** A path parameter that must be an id; anything else names nothing here. */
function idParam(params: unknown, name: string): string {
  const value = (params as Record<string, unknown> | null)?.[name];
  if (typeof value !== "string" || !UUID.test(value)) throw new AppError("not_found", 404);
  return value;
}

function limitParam(query: unknown): number {
  const raw = (query as Record<string, unknown> | null)?.limit;
  if (raw === undefined) return MENTIONS_DEFAULT;
  const limit = Number(raw);
  if (!Number.isInteger(limit) || limit < 1 || limit > MENTIONS_MAX) {
    throw new AppError("invalid", 400, { field: "limit", max: MENTIONS_MAX });
  }
  return limit;
}

/** Where each mentioning comment was written. Tasks and projects are read once each. */
async function withPlaces(ctx: CommandCtx, comments: Comment[]): Promise<CommentMentioned[]> {
  const tasks = new Map<string, Task | null>();
  const projects = new Map<string, Project | null>();
  const out: CommentMentioned[] = [];
  for (const comment of comments) {
    if (!tasks.has(comment.taskId)) tasks.set(comment.taskId, await ctx.data.tasks.get(comment.taskId));
    if (!projects.has(comment.projectId)) projects.set(comment.projectId, await ctx.data.projects.get(comment.projectId));
    const task = tasks.get(comment.taskId);
    const project = projects.get(comment.projectId);
    if (!task || !project) continue;
    out.push({
      type: "comment_mentioned",
      id: comment.id,
      comment,
      taskTitle: task.title,
      projectKey: project.key,
      projectName: project.name,
    });
  }
  return out;
}

export function registerRoutes(ext: ExtensionHost): void {
  ext.route("GET", "/api/w/:ws/ext/comments/tasks/:taskId", async (ctx, request) => {
    const task = await ctx.data.tasks.get(idParam(request.params, "taskId"));
    if (!task) throw new AppError("not_found", 404);
    return ctx.data.comments.list(task.id);
  });

  ext.route("GET", "/api/w/:ws/ext/comments/projects/:projectId/counts", async (ctx, request) => {
    const project = await ctx.data.projects.get(idParam(request.params, "projectId"));
    if (!project) throw new AppError("not_found", 404);
    return ctx.data.comments.counts(project.id);
  });

  ext.route("GET", "/api/w/:ws/ext/comments/mentions", async (ctx, request) => {
    const comments = await ctx.data.comments.mentioning(ctx.member.userId, limitParam(request.query));
    return withPlaces(ctx, comments);
  });
}
