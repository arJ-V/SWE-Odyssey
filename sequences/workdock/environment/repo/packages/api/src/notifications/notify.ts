// Who is told about a change (docs/adr/0012-notifications.md). Every change the activity log
// records is offered here, in its transaction, with the same actor, action and values the log
// keeps; the rules below decide who hears about it:
//
//   mention            the people a comment mentions, once per comment (an edit tells only the
//                      people it newly mentions; deleting the comment takes these back)
//   comment            the person a task is assigned to, when someone else comments on it and does
//                      not mention them
//   assigned           the person a task is newly assigned to, by someone else
//   project_archived   the people who watch a project, when someone else archives it
//   project_restored   ... or restores it
//   role_changed       the person whose role someone else changed
//
// Nobody is told about their own change, people who are no longer members are not told, and kinds a
// person muted are not written for them. A change that is rolled back (a command that fails, a step
// of `ext.attempt` that is undone) takes its notifications with it.
import {
  commentExcerpt,
  isRole,
  type ActivityRecord,
  type Comment,
  type NotificationKind,
  type Project,
  type Task,
} from "@workdock/shared";
import type { TenantCtx } from "../db/tenant.js";
import * as members from "../repos/members.js";
import * as notifications from "../repos/notifications.js";
import type { NotificationDraft } from "../repos/notifications.js";
import * as projects from "../repos/projects.js";
import * as tasks from "../repos/tasks.js";
import * as watchers from "../repos/watchers.js";

/** The comments extension's commands that write a comment's text (its manifest's ids). */
const COMMENT_WRITES = new Set(["comments.add", "comments.edit"]);
const COMMENT_ADDED = "comments.add";
const EXCERPT = 200;

function isA<T extends { type: string }>(value: unknown, type: T["type"]): value is T {
  return typeof value === "object" && value !== null && (value as { type?: unknown }).type === type;
}

/** What every draft of one change shares. */
function base(change: ActivityRecord, entity: string, entityId: string): Pick<NotificationDraft, "actorId" | "action" | "entity" | "entityId"> {
  return { actorId: change.actorId, action: change.action, entity, entityId };
}

async function forComment(t: TenantCtx, change: ActivityRecord, comment: Comment): Promise<NotificationDraft[]> {
  if (comment.deletedAt) {
    // The text is gone: so is what told people about it.
    await notifications.withdraw(t, "comment", comment.id);
    return [];
  }
  if (!COMMENT_WRITES.has(change.action)) return [];
  const task = await tasks.get(t, comment.taskId);
  if (!task) return [];
  const project = await projects.get(t, comment.projectId);
  const about = {
    ...base(change, "comment", comment.id),
    projectId: comment.projectId,
    projectKey: project?.key ?? null,
    taskId: task.id,
    title: task.title,
    excerpt: commentExcerpt(comment.body, EXCERPT),
  };
  const drafts: NotificationDraft[] = [];
  const mentioned = comment.mentions.map((mention) => mention.userId);
  const told = mentioned.length ? await notifications.recipientsOf(t, "mention", "comment", comment.id) : new Set<string>();
  for (const userId of new Set(mentioned)) {
    if (!told.has(userId)) drafts.push({ ...about, recipientId: userId, kind: "mention" });
  }
  if (change.action === COMMENT_ADDED && task.assigneeId && !mentioned.includes(task.assigneeId)) {
    drafts.push({ ...about, recipientId: task.assigneeId, kind: "comment" });
  }
  return drafts;
}

async function forTask(t: TenantCtx, change: ActivityRecord, task: Task): Promise<NotificationDraft[]> {
  // The subject read before the change: the task itself for an update, its project (or nothing)
  // when the change made the task.
  const was = isA<Task>(change.before, "task") ? change.before.assigneeId : null;
  if (!task.assigneeId || task.assigneeId === was) return [];
  const project = await projects.get(t, task.projectId);
  return [
    {
      ...base(change, "task", task.id),
      recipientId: task.assigneeId,
      kind: "assigned",
      projectId: task.projectId,
      projectKey: project?.key ?? null,
      taskId: task.id,
      title: task.title,
    },
  ];
}

async function forProject(t: TenantCtx, change: ActivityRecord, project: Project): Promise<NotificationDraft[]> {
  const before = isA<Project>(change.before, "project") ? change.before : null;
  if (!before) {
    // A change that answered with a project it had no project to work on made it (a template's new
    // project): its maker watches it.
    if (change.actorId && change.before == null && project.status === "active") {
      await watchers.watch(t, project.id, change.actorId);
    }
    return [];
  }
  if (before.status === project.status) return [];
  const kind: NotificationKind = project.status === "archived" ? "project_archived" : "project_restored";
  return (await watchers.watchersOf(t, project.id)).map((userId) => ({
    ...base(change, "project", project.id),
    recipientId: userId,
    kind,
    projectId: project.id,
    projectKey: project.key,
    taskId: null,
    title: project.name,
  }));
}

function forMembership(change: ActivityRecord): NotificationDraft[] {
  const before = (change.before ?? {}) as { role?: unknown };
  const after = (change.after ?? {}) as { role?: unknown };
  const detail = (change.detail ?? {}) as { userId?: unknown };
  if (!change.entityId || typeof detail.userId !== "string") return [];
  if (!isRole(after.role) || before.role === after.role) return [];
  return [
    {
      ...base(change, "membership", change.entityId),
      recipientId: detail.userId,
      kind: "role_changed",
      projectId: null,
      projectKey: null,
      taskId: null,
      title: after.role,
      detail: { roleBefore: isRole(before.role) ? before.role : null, roleAfter: after.role },
    },
  ];
}

/** The notifications a change calls for, before anyone is left out. */
async function drafts(t: TenantCtx, change: ActivityRecord): Promise<NotificationDraft[]> {
  const after = change.after;
  if (isA<Comment>(after, "comment")) return forComment(t, change, after);
  if (isA<Task>(after, "task")) return forTask(t, change, after);
  if (isA<Project>(after, "project")) return forProject(t, change, after);
  if (change.entity === "membership") return forMembership(change);
  return [];
}

/** Writes the notifications a recorded change calls for, in the change's transaction. */
export async function notifyChange(t: TenantCtx, change: ActivityRecord): Promise<number> {
  const wanted = (await drafts(t, change)).filter((draft) => draft.recipientId !== change.actorId);
  if (wanted.length === 0) return 0;
  const current = new Set((await members.list(t)).map((member) => member.userId));
  const muted = await notifications.mutedBy(t, [...new Set(wanted.map((draft) => draft.recipientId))]);
  const seen = new Set<string>();
  const kept = wanted.filter((draft) => {
    const key = `${draft.recipientId} ${draft.kind}`;
    if (seen.has(key) || !current.has(draft.recipientId) || muted.get(draft.recipientId)?.has(draft.kind)) return false;
    seen.add(key);
    return true;
  });
  return notifications.insert(t, kept);
}
