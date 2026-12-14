// The comments commands in the palette. The "Discussion" panel under a task
// (packages/client/src/views/comments/) is where most people comment; these are for the keyboard.
import {
  can,
  COMMENT_REACTIONS,
  commentExcerpt,
  REACTION_LABELS,
  type Comment,
  type Me,
  type PaletteApi,
  type RunContext,
  type Task,
} from "@workdock/shared";

async function pickTask(c: RunContext): Promise<Task | null> {
  if (!c.project) return null;
  const tasks = await c.get<Task[]>(`/api/w/${c.ws}/projects/${c.project.id}/tasks`);
  if (tasks.length === 0) {
    c.toast("This project has no tasks to comment on");
    return null;
  }
  const index = await c.choose("Task", tasks.map((task) => task.title));
  return index === null ? null : tasks[index];
}

async function thread(c: RunContext, task: Task): Promise<Comment[]> {
  return (await c.get<Comment[]>(`/api/w/${c.ws}/ext/comments/tasks/${task.id}`)).filter((comment) => !comment.deletedAt);
}

async function pickComment(c: RunContext, comments: Comment[], none = "No comments you can change on that task"): Promise<Comment | null> {
  if (comments.length === 0) {
    c.toast(none);
    return null;
  }
  const index = await c.choose(
    "Comment",
    comments.map((comment) => `${comment.authorName}: ${commentExcerpt(comment.body, 80)}`),
  );
  return index === null ? null : comments[index];
}

export function activate(palette: PaletteApi) {
  palette.register("comments.add", {
    async run(c) {
      const task = await pickTask(c);
      if (!task) return;
      const body = await c.prompt(`Comment on ${task.title}`);
      if (!body?.trim()) return;
      const comment = (await c.server({ taskId: task.id, body })) as Comment;
      const mentioned = comment.mentions.map((mention) => mention.displayName);
      c.toast(mentioned.length ? `Commented, mentioning ${mentioned.join(", ")}` : `Commented on ${task.title}`);
    },
  });

  palette.register("comments.edit", {
    async run(c) {
      const task = await pickTask(c);
      if (!task) return;
      const me = await c.get<Me>("/api/me");
      const comment = await pickComment(c, (await thread(c, task)).filter((each) => each.authorId === me.id));
      if (!comment) return;
      const body = await c.prompt("Comment", comment.body);
      if (!body?.trim() || body === comment.body) return;
      await c.server({ commentId: comment.id, body });
      c.toast("Comment changed");
    },
  });

  palette.register("comments.react", {
    async run(c) {
      const task = await pickTask(c);
      if (!task) return;
      const comment = await pickComment(c, await thread(c, task), "That task has no comments yet");
      if (!comment) return;
      const me = await c.get<Me>("/api/me");
      const given = (reaction: string) => comment.reactions.some((r) => r.reaction === reaction && r.userIds.includes(me.id));
      const index = await c.choose(
        "Reaction",
        COMMENT_REACTIONS.map((r) => `${REACTION_LABELS[r].symbol} ${REACTION_LABELS[r].name}${given(r) ? " (take back)" : ""}`),
      );
      if (index === null) return;
      const reaction = COMMENT_REACTIONS[index];
      await c.server({ commentId: comment.id, reaction, on: !given(reaction) });
      c.toast(given(reaction) ? "Reaction taken back" : `Reacted ${REACTION_LABELS[reaction].symbol}`);
    },
  });

  palette.register("comments.delete", {
    async run(c) {
      const task = await pickTask(c);
      if (!task) return;
      const me = await c.get<Me>("/api/me");
      const role = me.memberships.find((membership) => membership.workspace.slug === c.ws)?.role;
      const moderator = can(role, "comments.moderate");
      const comment = await pickComment(c, (await thread(c, task)).filter((each) => moderator || each.authorId === me.id));
      if (!comment) return;
      await c.server({ commentId: comment.id });
      c.toast(comment.authorId === me.id ? "Comment deleted" : `Deleted ${comment.authorName}'s comment`);
    },
  });
}
