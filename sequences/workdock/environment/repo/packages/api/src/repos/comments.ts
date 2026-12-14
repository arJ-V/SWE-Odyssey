// owns: comments, comment_mentions, comment_reactions, directory.users
// Task discussion (the comments extension, docs/adr/0011-comments-and-templates.md). Reached only
// through `ctx.data.comments` (extensions/context.ts). Names are read from the people directory at
// read time, so a renamed person shows under their new name in old threads.
import { COMMENT_REACTIONS, type Comment, type CommentCount, type CommentReaction, type MentionInput } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface CommentRow {
  id: string;
  task_id: string;
  project_id: string;
  author_id: string;
  author_name: string;
  body: string;
  mentions: { userId: string; handle: string; displayName: string }[] | null;
  reactions: { reaction: CommentReaction; userIds: string[] }[] | null;
  created_at: Date;
  edited_at: Date | null;
  deleted_at: Date | null;
  deleted_by: string | null;
}

const SELECT = `
  SELECT c.id, c.task_id, c.project_id, c.author_id, a.display_name AS author_name, c.body,
         c.created_at, c.edited_at, c.deleted_at, c.deleted_by,
         coalesce((SELECT json_agg(json_build_object('userId', m.user_id, 'handle', m.handle,
                                                     'displayName', u.display_name) ORDER BY m.position)
                   FROM comment_mentions m JOIN directory.users u ON u.id = m.user_id
                   WHERE m.comment_id = c.id), '[]'::json) AS mentions,
         coalesce((SELECT json_agg(json_build_object('reaction', r.reaction, 'userIds', r.user_ids))
                   FROM (SELECT reaction, array_agg(user_id ORDER BY created_at, user_id) AS user_ids
                         FROM comment_reactions WHERE comment_id = c.id GROUP BY reaction) r), '[]'::json) AS reactions
  FROM comments c
  JOIN directory.users a ON a.id = c.author_id`;

function toComment(row: CommentRow): Comment {
  return {
    type: "comment",
    id: row.id,
    taskId: row.task_id,
    projectId: row.project_id,
    authorId: row.author_id,
    authorName: row.author_name,
    body: row.body,
    mentions: row.mentions ?? [],
    reactions: (row.reactions ?? []).sort(
      (a, b) => COMMENT_REACTIONS.indexOf(a.reaction) - COMMENT_REACTIONS.indexOf(b.reaction),
    ),
    createdAt: row.created_at.toISOString(),
    editedAt: row.edited_at ? row.edited_at.toISOString() : null,
    deletedAt: row.deleted_at ? row.deleted_at.toISOString() : null,
    deletedBy: row.deleted_by,
  };
}

/** A task's thread, oldest first; deleted comments stay in place without their text. */
export async function list(ctx: TenantCtx, taskId: string): Promise<Comment[]> {
  const rows = await query<CommentRow>(
    ctx.db,
    `${SELECT}
     WHERE c.workspace_id = $1 AND c.task_id = $2
     ORDER BY c.created_at, c.id`,
    [ctx.workspaceId, taskId],
  );
  return rows.map(toComment);
}

export async function get(ctx: TenantCtx, id: string): Promise<Comment | null> {
  const rows = await query<CommentRow>(ctx.db, `${SELECT} WHERE c.workspace_id = $1 AND c.id = $2`, [ctx.workspaceId, id]);
  return rows[0] ? toComment(rows[0]) : null;
}

/** Comment counts of a project's tasks that have any. */
export async function counts(ctx: TenantCtx, projectId: string): Promise<CommentCount[]> {
  const rows = await query<{ task_id: string; count: number; last_at: Date }>(
    ctx.db,
    `SELECT task_id, count(*)::int AS count, max(created_at) AS last_at
     FROM comments
     WHERE workspace_id = $1 AND project_id = $2 AND deleted_at IS NULL
     GROUP BY task_id
     ORDER BY task_id`,
    [ctx.workspaceId, projectId],
  );
  return rows.map((row) => ({ type: "comment_count", id: row.task_id, count: row.count, lastAt: row.last_at.toISOString() }));
}

/** The newest comments that mention a person, deleted ones left out. */
export async function mentioning(ctx: TenantCtx, userId: string, limit = 50): Promise<Comment[]> {
  const rows = await query<CommentRow>(
    ctx.db,
    `${SELECT}
     WHERE c.workspace_id = $1 AND c.deleted_at IS NULL
       AND c.id IN (SELECT comment_id FROM comment_mentions WHERE workspace_id = $1 AND user_id = $2)
     ORDER BY c.created_at DESC, c.id DESC
     LIMIT $3`,
    [ctx.workspaceId, userId, Math.min(Math.max(limit, 1), 200)],
  );
  return rows.map(toComment);
}

/** Replaces a comment's mentions with `mentions`, in their order. */
async function setMentions(ctx: TenantCtx, commentId: string, mentions: readonly MentionInput[]): Promise<void> {
  await query(ctx.db, "DELETE FROM comment_mentions WHERE workspace_id = $1 AND comment_id = $2", [ctx.workspaceId, commentId]);
  if (mentions.length === 0) return;
  await query(
    ctx.db,
    `INSERT INTO comment_mentions (comment_id, workspace_id, user_id, handle, position)
     SELECT $2, $1, m.user_id, m.handle, m.position - 1
     FROM unnest($3::uuid[], $4::text[]) WITH ORDINALITY AS m (user_id, handle, position)
     ON CONFLICT (comment_id, user_id) DO NOTHING`,
    [ctx.workspaceId, commentId, mentions.map((m) => m.userId), mentions.map((m) => m.handle)],
  );
}

/** A new comment by the context's person on a task of `projectId` (the caller has checked both). */
export async function add(
  ctx: TenantCtx,
  taskId: string,
  projectId: string,
  body: string,
  mentions: readonly MentionInput[],
): Promise<Comment> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `INSERT INTO comments (workspace_id, project_id, task_id, author_id, body)
     VALUES ($1, $2, $3, $4, $5)
     RETURNING id`,
    [ctx.workspaceId, projectId, taskId, ctx.userId, body],
  );
  await setMentions(ctx, rows[0].id, mentions);
  return (await get(ctx, rows[0].id))!;
}

/** New text for a comment that is not deleted; null when there is no such comment. */
export async function edit(ctx: TenantCtx, id: string, body: string, mentions: readonly MentionInput[]): Promise<Comment | null> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE comments SET body = $3, edited_at = now()
     WHERE workspace_id = $1 AND id = $2 AND deleted_at IS NULL
     RETURNING id`,
    [ctx.workspaceId, id, body],
  );
  if (!rows[0]) return null;
  await setMentions(ctx, id, mentions);
  return get(ctx, id);
}

/** Deletes a comment: its text, mentions and reactions go, the row stays with who deleted it and when. */
export async function remove(ctx: TenantCtx, id: string): Promise<Comment | null> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE comments SET body = '', deleted_at = now(), deleted_by = $3
     WHERE workspace_id = $1 AND id = $2 AND deleted_at IS NULL
     RETURNING id`,
    [ctx.workspaceId, id, ctx.userId],
  );
  if (!rows[0]) return null;
  await setMentions(ctx, id, []);
  await query(ctx.db, "DELETE FROM comment_reactions WHERE workspace_id = $1 AND comment_id = $2", [ctx.workspaceId, id]);
  return get(ctx, id);
}

/** Gives (`on`) or takes back the context's person's reaction to a comment that is not deleted;
 * null when there is no such comment. Giving one twice, or taking back one never given, is a no-op. */
export async function react(ctx: TenantCtx, id: string, reaction: CommentReaction, on: boolean): Promise<Comment | null> {
  const live = await query<{ id: string }>(
    ctx.db,
    "SELECT id FROM comments WHERE workspace_id = $1 AND id = $2 AND deleted_at IS NULL",
    [ctx.workspaceId, id],
  );
  if (!live[0]) return null;
  if (on) {
    await query(
      ctx.db,
      `INSERT INTO comment_reactions (comment_id, workspace_id, user_id, reaction) VALUES ($2, $1, $3, $4)
       ON CONFLICT DO NOTHING`,
      [ctx.workspaceId, id, ctx.userId, reaction],
    );
  } else {
    await query(
      ctx.db,
      "DELETE FROM comment_reactions WHERE workspace_id = $1 AND comment_id = $2 AND user_id = $3 AND reaction = $4",
      [ctx.workspaceId, id, ctx.userId, reaction],
    );
  }
  return get(ctx, id);
}
