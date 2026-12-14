// How a notification reads (docs/adr/0012-notifications.md). The Inbox and the digest email say the
// same thing in the same words, so both read a notification with these functions. Text only: the
// client renders the parts, and the digest is plain text.
import type { Notification, NotificationKind } from "./schemas/notification.js";

/** What each kind is called where people choose what they hear about (the Inbox's filter, the
 * preferences). */
export const NOTIFICATION_KIND_LABELS: Record<NotificationKind, string> = {
  mention: "Mentions of you",
  assigned: "Tasks assigned to you",
  comment: "Comments on tasks assigned to you",
  project_archived: "Projects you watch being archived",
  project_restored: "Projects you watch being restored",
  role_changed: "Changes to your role",
};

/** The pieces of a notification's sentence: who did it, what they did, to what, and where. */
export interface NotificationLine {
  who: string;
  /** The verb phrase, without the subject: "mentioned you on". */
  did: string;
  /** The task, project or role it was about, as it was then. */
  what: string;
  /** Anything after the object: ", which is assigned to you". */
  after: string;
  /** The project's key, when the notification is about something in a project. */
  where: string | null;
  /** The start of the comment, for mentions and comments. */
  quote: string | null;
}

const SYSTEM = "Workdock";

function role(value: string | null): string {
  return value ?? "no role";
}

export function notificationLine(n: Pick<Notification, "kind" | "actorName" | "title" | "excerpt" | "projectKey" | "roleBefore" | "roleAfter">): NotificationLine {
  const who = n.actorName ?? SYSTEM;
  const quote = n.excerpt ? n.excerpt : null;
  switch (n.kind) {
    case "mention":
      return { who, did: "mentioned you on", what: n.title, after: "", where: n.projectKey, quote };
    case "assigned":
      return { who, did: "assigned you", what: n.title, after: "", where: n.projectKey, quote: null };
    case "comment":
      return { who, did: "commented on", what: n.title, after: ", which is assigned to you", where: n.projectKey, quote };
    case "project_archived":
      return { who, did: "archived", what: n.title, after: ", which you watch", where: n.projectKey, quote: null };
    case "project_restored":
      return { who, did: "restored", what: n.title, after: ", which you watch", where: n.projectKey, quote: null };
    default:
      return {
        who,
        did: "changed your role to",
        what: role(n.roleAfter),
        after: n.roleBefore ? ` (it was ${n.roleBefore})` : "",
        where: null,
        quote: null,
      };
  }
}

/** The notification as one sentence: `Ana Ruiz mentioned you on “Fix the login page” (WEB)`. */
export function notificationSentence(n: Parameters<typeof notificationLine>[0]): string {
  const line = notificationLine(n);
  const object = n.kind === "role_changed" ? line.what : `“${line.what}”`;
  const where = line.where ? ` (${line.where})` : "";
  return `${line.who} ${line.did} ${object}${line.after}${where}`;
}

/**
 * Where a notification leads in the app, from the workspace's root: the project (with its task
 * open), or the members page for a role change. A notification about a project that is gone still
 * leads to the project's address; the page says it is not there.
 */
export function notificationPath(ws: string, n: Pick<Notification, "kind" | "projectKey" | "taskId">): string {
  const base = `/w/${encodeURIComponent(ws)}`;
  if (n.kind === "role_changed" || !n.projectKey) return `${base}/members`;
  const project = `${base}/p/${encodeURIComponent(n.projectKey)}`;
  return n.taskId ? `${project}?task=${encodeURIComponent(n.taskId)}` : project;
}

/** The notifications of a digest, by project (in the order each project first appears), with the
 * ones about the workspace itself (role changes) last. */
export function digestGroups<T extends Pick<Notification, "projectKey">>(list: T[]): { projectKey: string | null; items: T[] }[] {
  const groups = new Map<string | null, T[]>();
  for (const item of list) {
    const key = item.projectKey ?? null;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(item);
  }
  const keyed = [...groups.entries()].filter(([key]) => key !== null);
  const loose = groups.get(null);
  return [...keyed.map(([projectKey, items]) => ({ projectKey, items })), ...(loose ? [{ projectKey: null, items: loose }] : [])];
}

/** A digest's subject line. */
export function digestSubject(count: number, workspaceName: string): string {
  return count === 1 ? `1 update in ${workspaceName}` : `${count} updates in ${workspaceName}`;
}
