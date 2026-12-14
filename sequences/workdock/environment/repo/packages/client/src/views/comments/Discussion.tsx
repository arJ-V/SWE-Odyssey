// A task's discussion (the comments extension): the thread, oldest first, and the box to add to it.
// People change and delete their own comments here; with `comments.moderate` they delete anyone's.
// Shown only while the comments extension is on in the workspace (the caller asks extensionOn);
// while open it looks for new comments every 30 seconds.
import { useEffect, useState } from "react";
import { can, type Comment, type CommentReaction, type Me, type Membership, type Project, type Task } from "@workdock/shared";
import { ApiError, http } from "../../api/http";
import { membershipOf } from "../../auth/useMe";
import { keys } from "../../cache/keys";
import { store } from "../../cache/store";
import { useMutation } from "../../cache/useMutation";
import { useQuery } from "../../cache/useQuery";
import { toast } from "../Toasts";
import { CommentText } from "./CommentText";
import { Composer } from "./Composer";
import { Reactions } from "./Reactions";

/** How often an open discussion looks for other people's comments, while the page is visible. */
const REFRESH_MS = 30_000;

function when(at: string): string {
  const date = new Date(at);
  const today = new Date().toDateString() === date.toDateString();
  return today
    ? date.toLocaleTimeString(undefined, { timeStyle: "short" })
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function failure(error: unknown): string {
  if (!(error instanceof ApiError)) return String(error);
  if (error.code === "already_archived") return "The project is archived: its discussions are read-only.";
  if (error.code === "extension_disabled") return "Comments are switched off in this workspace.";
  const reason = (error.body as { reason?: string } | null)?.reason;
  if (reason === "too_many_mentions") return "A comment can mention at most 20 people.";
  return `Could not save the comment (${error.code}).`;
}

export function Discussion({ ws, me, task, onClose }: { ws: string; me: Me; task: Task; onClose?: () => void }) {
  // The project's status decides whether the thread takes new comments; read by id, it follows
  // archive and restore like the project page (projects.detail).
  const project = useQuery(keys.projectDetail(ws, task.projectId), () => http.get<Project>(`/api/w/${ws}/projects/${task.projectId}`));
  const archived = project.data?.status === "archived";
  const role = membershipOf(me, ws)?.role;
  const canWrite = can(role, "comments.write") && !archived;
  const moderator = can(role, "comments.moderate");
  const [editing, setEditing] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void store.invalidate(["comments.list"], ws);
    }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [ws]);

  const thread = useQuery(keys.commentThread(ws, task.id), () =>
    http.get<Comment[]>(`/api/w/${ws}/ext/comments/tasks/${task.id}`),
  );
  const members = useQuery(keys.membersList(ws), () => http.get<Membership[]>(`/api/w/${ws}/members`));

  const add = useMutation({
    request: (body: string) => http.post<Comment>(`/api/w/${ws}/cmd/comments.add`, { args: { taskId: task.id, body } }),
    invalidates: ["comments.list"],
    append: () => keys.commentThread(ws, task.id),
  });
  const edit = useMutation({
    request: (input: { commentId: string; body: string }) => http.post<Comment>(`/api/w/${ws}/cmd/comments.edit`, { args: input }),
    invalidates: ["comments.list"],
  });
  const remove = useMutation({
    request: (commentId: string) => http.post<Comment>(`/api/w/${ws}/cmd/comments.delete`, { args: { commentId } }),
    invalidates: ["comments.list"],
  });

  const react = useMutation({
    request: (input: { commentId: string; reaction: CommentReaction; on: boolean }) =>
      http.post<Comment>(`/api/w/${ws}/cmd/comments.react`, { args: input }),
    invalidates: ["comments.list"],
  });

  async function attempt(work: () => Promise<unknown>): Promise<boolean> {
    try {
      await work();
      return true;
    } catch (error) {
      toast(failure(error));
      return false;
    }
  }

  const comments = (thread.data ?? []).filter(Boolean);
  const people = (members.data ?? []).filter(Boolean);

  return (
    <section className="discussion" aria-label={`Discussion of ${task.title}`}>
      <header className="discussion-head">
        <h3>Discussion</h3>
        {onClose && (
          <button type="button" onClick={onClose}>
            Hide discussion
          </button>
        )}
      </header>
      {thread.status === "error" && <p className="muted">The discussion is not available here.</p>}
      {thread.status === "ready" && comments.length === 0 && (
        <p className="muted">{canWrite ? "No comments yet. Start the discussion." : "No comments."}</p>
      )}
      <ol aria-label="Comments" className="comments">
        {comments.map((comment) => {
          const own = comment.authorId === me.id;
          const stamp = when(comment.createdAt);
          if (comment.deletedAt) {
            return (
              <li key={comment.id} id={`comment-${comment.id}`} className="comment deleted">
                <span className="muted">
                  A comment by {comment.authorName} was deleted{comment.deletedBy === comment.authorId ? "" : " by a moderator"}.
                </span>
              </li>
            );
          }
          return (
            <li key={comment.id} id={`comment-${comment.id}`} className={comment.mentions.some((m) => m.userId === me.id) ? "comment mentions-me" : "comment"}>
              <header>
                <span className="who">{comment.authorName}</span>{" "}
                <time dateTime={comment.createdAt} className="muted">
                  {stamp}
                </time>
                {comment.editedAt && (
                  <span className="muted" title={`Edited ${when(comment.editedAt)}`}>
                    {" "}
                    (edited)
                  </span>
                )}
              </header>
              {editing === comment.id ? (
                <Composer
                  label="Edit comment"
                  members={people}
                  initial={comment.body}
                  submitLabel="Save comment"
                  pending={edit.pending}
                  onCancel={() => setEditing(null)}
                  onSubmit={async (body) => {
                    const saved = await attempt(() => edit.run({ commentId: comment.id, body }));
                    if (saved) setEditing(null);
                    return saved;
                  }}
                />
              ) : (
                <CommentText body={comment.body} mentions={comment.mentions} />
              )}
              <Reactions
                comment={comment}
                meId={me.id}
                members={people}
                canReact={canWrite}
                pending={react.pending}
                onReact={(reaction, on) => void attempt(() => react.run({ commentId: comment.id, reaction, on }))}
              />
              {editing !== comment.id && (own || moderator) && (
                <div className="comment-actions">
                  {own && canWrite && (
                    <button type="button" aria-label={`Edit comment by ${comment.authorName}, ${stamp}`} onClick={() => setEditing(comment.id)}>
                      Edit
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={`Delete comment by ${comment.authorName}, ${stamp}`}
                    disabled={remove.pending}
                    onClick={() => {
                      if (window.confirm(own ? "Delete your comment?" : `Delete ${comment.authorName}'s comment?`)) {
                        void attempt(() => remove.run(comment.id));
                      }
                    }}
                  >
                    Delete
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {canWrite && (
        <Composer
          label="Comment"
          members={people}
          submitLabel="Post comment"
          pending={add.pending}
          onSubmit={(body) => attempt(() => add.run(body))}
        />
      )}
      {archived && <p className="muted">The project is archived; its discussions are read-only.</p>}
    </section>
  );
}
