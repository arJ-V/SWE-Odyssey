// The daily digest (docs/adr/0012-notifications.md), run by `dockctl worker`. For each person with
// a digest due in a workspace, one email: the notifications they have not read in the app and no
// digest carried yet, by project, with a link to each. A digest is sent at most once a day per
// person and workspace; a person who turned the digest off gets none; kinds of a switched-off
// extension wait (they are mailed if it is switched back on within the window).
//
// Each digest is its own transaction: the message is appended to the sink, then the digest and the
// notifications it carried are recorded. A crash between the two sends that digest again on the
// next run (at least once, never lost).
import {
  digestGroups,
  digestSubject,
  NOTIFICATION_KIND_EXTENSION,
  NOTIFICATION_KINDS,
  notificationLine,
  notificationPath,
  type Notification,
  type NotificationKind,
  type Workspace,
} from "@workdock/shared";
import { randomUUID } from "node:crypto";
import { databaseNow, dueDigests, withDigestLock, type DigestWindow } from "../db/digests.js";
import { inTransaction, workspacesByIds } from "../db/tenant.js";
import * as extensions from "../repos/extensions.js";
import * as notifications from "../repos/notifications.js";
import { appendToSink, mailbox, mboxEntry, type MailMessage } from "./mail.js";

export interface DigestOptions {
  /** The run's clock; the database's now when absent. */
  now?: Date;
  quietMinutes?: number;
  windowDays?: number;
  gapHours?: number;
  /** The mbox file the messages are appended to. */
  sink: string;
  /** Where the app is, for links: `https://workdock.example`. */
  baseUrl: string;
  /** The sender: `Workdock <digest@...>`. */
  from: string;
  /** Compose and report, but send and record nothing. */
  dryRun?: boolean;
}

export interface DigestSent {
  workspace: string;
  to: string;
  subject: string;
  items: number;
  messageId: string;
}

export interface DigestReport {
  now: string;
  due: number;
  sent: DigestSent[];
  /** Due digests with nothing left to send once hidden kinds were left out. */
  empty: number;
}

export const DIGEST_DEFAULTS = { quietMinutes: 10, windowDays: 7, gapHours: 20 };

/** The extensions notifications can come from (mentions and comments: comments). */
const KIND_OWNERS = [...new Set(Object.values(NOTIFICATION_KIND_EXTENSION))] as string[];

function hiddenFor(on: string[]): NotificationKind[] {
  return NOTIFICATION_KINDS.filter((kind) => {
    const owner = NOTIFICATION_KIND_EXTENSION[kind];
    return owner !== undefined && !on.includes(owner);
  });
}

function timeOf(at: string): string {
  return `${at.slice(0, 10)} ${at.slice(11, 16)} UTC`;
}

/** The digest's text. */
export function digestText(input: {
  workspace: Workspace;
  name: string;
  items: Notification[];
  baseUrl: string;
}): string {
  const { workspace, items, baseUrl } = input;
  const link = (path: string) => `${baseUrl.replace(/\/+$/, "")}${path}`;
  const lines: string[] = [
    `Hello ${input.name},`,
    "",
    items.length === 1
      ? `One thing happened in ${workspace.name} that you have not seen in Workdock yet.`
      : `${items.length} things happened in ${workspace.name} that you have not seen in Workdock yet.`,
  ];
  for (const group of digestGroups(items)) {
    lines.push("", group.projectKey ?? workspace.name);
    for (const item of group.items) {
      const line = notificationLine(item);
      const object = item.kind === "role_changed" ? line.what : `“${line.what}”`;
      lines.push(`  - ${line.who} ${line.did} ${object}${line.after} (${timeOf(item.createdAt)})`);
      if (line.quote) lines.push(`      “${line.quote}”`);
      lines.push(`      ${link(notificationPath(workspace.slug, item))}`);
    }
  }
  const inbox = link(`/w/${encodeURIComponent(workspace.slug)}/inbox`);
  lines.push(
    "",
    `Your Inbox: ${inbox}`,
    "",
    "You get this email at most once a day, when something you have not read is waiting for you.",
    `To stop it, or to choose what you hear about, open the Inbox's settings: ${inbox}?settings`,
  );
  return lines.join("\n");
}

/** One person's digest for one workspace, in its own transaction. Null when nothing is left to send. */
async function sendOne(
  due: { workspaceId: string; recipientId: string },
  workspace: Workspace,
  options: DigestOptions & { now: Date },
  window: { since: string; until: string },
): Promise<DigestSent | null> {
  return inTransaction(due.workspaceId, due.recipientId, async (t) => {
    const person = await notifications.recipient(t, due.recipientId);
    if (!person) return null;
    const hidden = hiddenFor(await extensions.enabledOf(t, KIND_OWNERS));
    const items = await notifications.unsent(t, due.recipientId, window, hidden);
    if (items.length === 0) return null;
    const subject = digestSubject(items.length, workspace.name);
    const messageId = `digest.${randomUUID()}@workdock`;
    const message: MailMessage = {
      from: options.from,
      to: { name: person.displayName, address: person.email },
      subject,
      date: options.now,
      messageId,
      headers: { "X-Workdock-Workspace": workspace.slug, "X-Workdock-Items": String(items.length) },
      text: digestText({ workspace, name: person.displayName, items, baseUrl: options.baseUrl }),
    };
    if (!options.dryRun) {
      appendToSink(options.sink, [mboxEntry(message, "digest@workdock")]);
      await notifications.recordDigest(t, due.recipientId, {
        sentAt: options.now.toISOString(),
        messageId,
        ids: items.map((item) => item.id),
      });
    }
    return { workspace: workspace.slug, to: mailbox(person.displayName, person.email), subject, items: items.length, messageId };
  });
}

/** Sends every digest that is due. One job at a time: a second one finds the lock taken and fails. */
export async function runDigests(options: DigestOptions): Promise<DigestReport> {
  return withDigestLock(async () => {
    const now = options.now ?? (await databaseNow());
    const w: DigestWindow = {
      now: now.toISOString(),
      quietMinutes: options.quietMinutes ?? DIGEST_DEFAULTS.quietMinutes,
      windowDays: options.windowDays ?? DIGEST_DEFAULTS.windowDays,
      gapHours: options.gapHours ?? DIGEST_DEFAULTS.gapHours,
    };
    const due = await dueDigests(w);
    const workspaces = new Map((await workspacesByIds([...new Set(due.map((d) => d.workspaceId))])).map((ws) => [ws.id, ws]));
    const until = new Date(now.getTime() - w.quietMinutes * 60_000).toISOString();
    const since = new Date(now.getTime() - w.windowDays * 86_400_000).toISOString();
    const report: DigestReport = { now: w.now, due: due.length, sent: [], empty: 0 };
    for (const item of due) {
      const workspace = workspaces.get(item.workspaceId);
      if (!workspace) continue;
      const sent = await sendOne(item, workspace, { ...options, now }, { since, until });
      if (sent) report.sent.push(sent);
      else report.empty++;
    }
    return report;
  });
}
