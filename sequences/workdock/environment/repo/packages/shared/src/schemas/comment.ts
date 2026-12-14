// Task discussion (the comments extension, docs/adr/0011-comments-and-templates.md): comments as
// the API answers them, and the arguments of the comments commands. A comment belongs to one task;
// it names the people it mentions, and a deleted comment stays in its thread without its text.
import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Timestamp, Uuid } from "./common.js";

/** The longest comment the API takes, in characters, after trimming. */
export const COMMENT_MAX_LENGTH = 4000;

/** A comment's text: plain text with `@handle` mentions, `inline code` and links. */
export const CommentText = Type.String({ minLength: 1, maxLength: COMMENT_MAX_LENGTH });

/** The reactions a comment can get, in the order they are shown. */
export const COMMENT_REACTIONS = ["thumbsup", "thumbsdown", "eyes", "check", "heart", "question"] as const;

export const CommentReactionName = Type.Union(COMMENT_REACTIONS.map((reaction) => Type.Literal(reaction)));

/** One reaction on a comment and who gave it, earliest first. */
export const CommentReactionSchema = Type.Object({
  reaction: CommentReactionName,
  userIds: Type.Array(Uuid),
});

/** A person a comment mentions, as they are named now. */
export const CommentMentionSchema = Type.Object({
  userId: Uuid,
  /** The handle the comment used (`@dev.ana`): the local part of the person's email, lower case. */
  handle: Type.String(),
  /** The person's current display name. */
  displayName: Type.String(),
});

/** A comment on a task. */
export const CommentSchema = Type.Object({
  type: Type.Literal("comment"),
  id: Uuid,
  taskId: Uuid,
  projectId: Uuid,
  authorId: Uuid,
  /** The author's current display name. */
  authorName: Type.String(),
  /** The text as written; empty once the comment is deleted. */
  body: Type.String(),
  /** The members of the workspace the text mentions, in the order they first appear. */
  mentions: Type.Array(CommentMentionSchema),
  /** The reactions it has, in the order of COMMENT_REACTIONS; none while deleted. */
  reactions: Type.Array(CommentReactionSchema),
  createdAt: Timestamp,
  /** When the author last changed the text; null if never. */
  editedAt: Nullable(Timestamp),
  /** When the comment was deleted, and by whom; null while it is there. */
  deletedAt: Nullable(Timestamp),
  deletedBy: Nullable(Uuid),
});

/** How many comments a task has (deleted ones not counted), for the task list's badges. */
export const CommentCountSchema = Type.Object({
  type: Type.Literal("comment_count"),
  /** The task's id: one count per task. */
  id: Uuid,
  count: Type.Integer({ minimum: 0 }),
  /** When the newest comment was written. */
  lastAt: Timestamp,
});

/** A comment that mentions the person asking, with where it was written. */
export const CommentMentionedSchema = Type.Object({
  type: Type.Literal("comment_mentioned"),
  /** The comment's id. */
  id: Uuid,
  comment: CommentSchema,
  taskTitle: Type.String(),
  projectKey: Type.String(),
  projectName: Type.String(),
});

export const CommentAddArgs = Type.Object(
  { taskId: Uuid, body: CommentText },
  { additionalProperties: false },
);

export const CommentEditArgs = Type.Object(
  { commentId: Uuid, body: CommentText },
  { additionalProperties: false },
);

export const CommentArgs = Type.Object({ commentId: Uuid }, { additionalProperties: false });

/** Gives (`on`: true) or takes back (false) one of the person's reactions to a comment. */
export const CommentReactArgs = Type.Object(
  { commentId: Uuid, reaction: CommentReactionName, on: Type.Boolean() },
  { additionalProperties: false },
);

export type Comment = Static<typeof CommentSchema>;
export type CommentMention = Static<typeof CommentMentionSchema>;
export type CommentCount = Static<typeof CommentCountSchema>;
export type CommentMentioned = Static<typeof CommentMentionedSchema>;
export type CommentReaction = (typeof COMMENT_REACTIONS)[number];
