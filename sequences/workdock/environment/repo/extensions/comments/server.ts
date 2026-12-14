// Comments: a discussion thread on each task (README.md). Anyone who can see a project reads its
// threads; writing takes `comments.write`. People change and delete their own comments; deleting
// someone else's takes `comments.moderate`. A project that is archived keeps its threads, read-only
// except for deletion.
import {
  AppError,
  can,
  CommentAddArgs,
  CommentArgs,
  CommentEditArgs,
  CommentReactArgs,
  CommentSchema,
  normalizeCommentBody,
  type CommandCtx,
  type Comment,
  type ExtensionHost,
  type Project,
  type Task,
} from "@workdock/shared";
import { resolveMentions } from "./mentions.js";
import { registerRoutes } from "./routes.js";

/** The task a comment is written on, and its project; refused once the project is archived. */
async function writableTask(ctx: CommandCtx, taskId: string): Promise<{ task: Task; project: Project }> {
  const task = await ctx.data.tasks.get(taskId);
  if (!task) throw new AppError("not_found", 404);
  const project = await ctx.data.projects.get(task.projectId);
  if (!project) throw new AppError("not_found", 404);
  if (project.status === "archived") throw new AppError("already_archived", 409);
  return { task, project };
}

/** The stored form of a body; a body of nothing but white space is refused like a missing one. */
function cleanBody(body: string): string {
  const clean = normalizeCommentBody(body);
  if (!clean) throw new AppError("invalid", 400, { field: "body" });
  return clean;
}

/** A comment the context's person may change: their own, and not deleted. */
async function ownComment(ctx: CommandCtx, commentId: string): Promise<Comment> {
  const comment = await ctx.data.comments.get(commentId);
  if (!comment) throw new AppError("not_found", 404);
  if (comment.deletedAt) throw new AppError("not_found", 404);
  if (comment.authorId !== ctx.member.userId) throw new AppError("forbidden", 403);
  return comment;
}

export function register(ext: ExtensionHost) {
  ext.command("comments.add", { args: CommentAddArgs, result: CommentSchema }, async (ctx, args) => {
    const { task } = await writableTask(ctx, args.taskId);
    const body = cleanBody(args.body);
    const mentions = await resolveMentions(ctx, body);
    return ctx.data.comments.add(task.id, task.projectId, body, mentions);
  });

  ext.command("comments.edit", { args: CommentEditArgs, result: CommentSchema }, async (ctx, args) => {
    const comment = await ownComment(ctx, args.commentId);
    await writableTask(ctx, comment.taskId);
    const body = cleanBody(args.body);
    if (body === comment.body) return comment;
    const mentions = await resolveMentions(ctx, body);
    const edited = await ctx.data.comments.edit(comment.id, body, mentions);
    if (!edited) throw new AppError("not_found", 404);
    return edited;
  });

  ext.command("comments.delete", { args: CommentArgs, result: CommentSchema }, async (ctx, args) => {
    const comment = await ctx.data.comments.get(args.commentId);
    if (!comment || comment.deletedAt) throw new AppError("not_found", 404);
    if (comment.authorId !== ctx.member.userId && !can(ctx.member.role, "comments.moderate")) {
      throw new AppError("forbidden", 403);
    }
    const deleted = await ctx.data.comments.remove(comment.id);
    if (!deleted) throw new AppError("not_found", 404);
    return deleted;
  });

  // Reactions follow the text's rules: anyone who may comment may react, not on a deleted comment,
  // and not once the project is archived.
  ext.command("comments.react", { args: CommentReactArgs, result: CommentSchema }, async (ctx, args) => {
    const comment = await ctx.data.comments.get(args.commentId);
    if (!comment || comment.deletedAt) throw new AppError("not_found", 404);
    await writableTask(ctx, comment.taskId);
    const reacted = await ctx.data.comments.react(comment.id, args.reaction, args.on);
    if (!reacted) throw new AppError("not_found", 404);
    return reacted;
  });

  registerRoutes(ext);
}
