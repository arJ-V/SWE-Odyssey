// owns: notification_outbox, notification_preferences, notification_digests, directory.users
// Notifications (docs/adr/0012-notifications.md). Written by the notification rules
// (packages/api/src/notifications/notify.ts) in the transaction of the change that caused them;
// read by the Inbox routes for the person asking (the context's user), and by the digest job.
import type {
  DigestSettingT,
  Notification,
  NotificationKind,
  NotificationPreferencesChange,
  Role,
} from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

/** A notification to write: for whom, what kind, and what it is about. */
export interface NotificationDraft {
  recipientId: string;
  kind: NotificationKind;
  actorId: string | null;
  action: string;
  entity: string;
  entityId: string;
  projectId: string | null;
  projectKey: string | null;
  taskId: string | null;
  title: string;
  excerpt?: string;
  detail?: Record<string, unknown>;
}

interface NotificationRow {
  id: string;
  kind: NotificationKind;
  actor_id: string | null;
  actor_name: string | null;
  action: string;
  entity: string;
  entity_id: string;
  project_id: string | null;
  project_key: string | null;
  task_id: string | null;
  title: string;
  excerpt: string;
  detail: { roleBefore?: Role; roleAfter?: Role } | null;
  created_at: Date;
  read_at: Date | null;
  digest_id: string | null;
}

const COLUMNS = `n.id, n.kind, n.actor_id, u.display_name AS actor_name, n.action, n.entity, n.entity_id, n.project_id,
  n.project_key, n.task_id, n.title, n.excerpt, n.detail, n.created_at, n.read_at, n.digest_id`;

function toNotification(row: NotificationRow): Notification {
  return {
    type: "notification",
    id: String(row.id),
    kind: row.kind,
    actorId: row.actor_id,
    actorName: row.actor_id ? row.actor_name : null,
    action: row.action,
    entity: row.entity,
    entityId: row.entity_id,
    projectId: row.project_id,
    projectKey: row.project_key,
    taskId: row.task_id,
    title: row.title,
    excerpt: row.excerpt,
    roleBefore: row.detail?.roleBefore ?? null,
    roleAfter: row.detail?.roleAfter ?? null,
    createdAt: row.created_at.toISOString(),
    readAt: row.read_at ? row.read_at.toISOString() : null,
    mailed: row.digest_id !== null,
  };
}

/** Cuts text to the column's limit, on a character boundary. */
function cut(text: string, max: number): string {
  const chars = [...text];
  return chars.length <= max ? text : `${chars.slice(0, max - 1).join("").trimEnd()}…`;
}

/** Writes notifications in the context's workspace and transaction; returns how many. */
export async function insert(ctx: TenantCtx, drafts: NotificationDraft[]): Promise<number> {
  if (drafts.length === 0) return 0;
  const rows = await query<{ id: string }>(
    ctx.db,
    `INSERT INTO notification_outbox (workspace_id, recipient_id, kind, actor_id, action, entity, entity_id, project_id,
                                      project_key, task_id, title, excerpt, detail)
     SELECT $1, d.recipient_id, d.kind, d.actor_id, d.action, d.entity, d.entity_id, d.project_id, d.project_key,
            d.task_id, d.title, d.excerpt, d.detail
     FROM jsonb_to_recordset($2::jsonb) AS d(recipient_id uuid, kind text, actor_id uuid, action text, entity text,
                                             entity_id uuid, project_id uuid, project_key text, task_id uuid,
                                             title text, excerpt text, detail jsonb)
     RETURNING id`,
    [
      ctx.workspaceId,
      JSON.stringify(
        drafts.map((d) => ({
          recipient_id: d.recipientId,
          kind: d.kind,
          actor_id: d.actorId,
          action: d.action,
          entity: d.entity,
          entity_id: d.entityId,
          project_id: d.projectId,
          project_key: d.projectKey,
          task_id: d.taskId,
          title: cut(d.title, 200),
          excerpt: cut(d.excerpt ?? "", 280),
          detail: d.detail ?? {},
        })),
      ),
    ],
  );
  return rows.length;
}

/** The people already told about an entity with a kind (a comment's mentions: an edit that keeps a
 * mention does not tell that person again). */
export async function recipientsOf(ctx: TenantCtx, kind: NotificationKind, entity: string, entityId: string): Promise<Set<string>> {
  const rows = await query<{ recipient_id: string }>(
    ctx.db,
    `SELECT DISTINCT recipient_id FROM notification_outbox
     WHERE workspace_id = $1 AND kind = $2 AND entity = $3 AND entity_id = $4`,
    [ctx.workspaceId, kind, entity, entityId],
  );
  return new Set(rows.map((row) => row.recipient_id));
}

/** Takes back what was said about an entity that is gone (a deleted comment: its text is not shown
 * again, in the Inbox or in a digest). Returns how many notifications went. */
export async function withdraw(ctx: TenantCtx, entity: string, entityId: string): Promise<number> {
  const rows = await query<{ id: string }>(
    ctx.db,
    "DELETE FROM notification_outbox WHERE workspace_id = $1 AND entity = $2 AND entity_id = $3 RETURNING id",
    [ctx.workspaceId, entity, entityId],
  );
  return rows.length;
}

export interface InboxFilter {
  unread?: boolean;
  kinds?: NotificationKind[] | null;
  /** Kinds not to show at all (their extension is switched off). */
  hidden?: NotificationKind[];
  before?: string;
  limit?: number;
}

function conditions(ctx: TenantCtx, recipientId: string, filter: InboxFilter) {
  const where = ["n.workspace_id = $1", "n.recipient_id = $2"];
  const params: unknown[] = [ctx.workspaceId, recipientId];
  const add = (sql: string, value: unknown) => {
    params.push(value);
    where.push(sql.replace("?", "$" + params.length));
  };
  if (filter.unread) where.push("n.read_at IS NULL");
  if (filter.kinds) add("n.kind = ANY(?::text[])", filter.kinds);
  if (filter.hidden?.length) add("NOT (n.kind = ANY(?::text[]))", filter.hidden);
  if (filter.before) add("n.id < ?::bigint", filter.before);
  return { where, params };
}

/** A person's notifications, newest first. */
export async function list(ctx: TenantCtx, recipientId: string, filter: InboxFilter = {}): Promise<Notification[]> {
  const { where, params } = conditions(ctx, recipientId, filter);
  params.push(filter.limit ?? 30);
  const rows = await query<NotificationRow>(
    ctx.db,
    `SELECT ${COLUMNS}
     FROM notification_outbox n
     LEFT JOIN directory.users u ON u.id = n.actor_id
     WHERE ${where.join(" AND ")}
     ORDER BY n.id DESC
     LIMIT $${params.length}`,
    params,
  );
  return rows.map(toNotification);
}

/** How many of a person's notifications are unread, and the newest one's id. */
export async function count(ctx: TenantCtx, recipientId: string, hidden: NotificationKind[] = []): Promise<{ unread: number; latestId: string | null }> {
  const rows = await query<{ unread: number; latest: string | null }>(
    ctx.db,
    `SELECT count(*) FILTER (WHERE read_at IS NULL)::int AS unread, max(id)::text AS latest
     FROM notification_outbox
     WHERE workspace_id = $1 AND recipient_id = $2 AND NOT (kind = ANY($3::text[]))`,
    [ctx.workspaceId, recipientId, hidden],
  );
  return { unread: rows[0]?.unread ?? 0, latestId: rows[0]?.latest ?? null };
}

/** Marks a person's notifications read: the ids given, or all up to `upTo`. Returns how many changed. */
export async function markRead(
  ctx: TenantCtx,
  recipientId: string,
  which: { ids?: string[]; upTo?: string },
  hidden: NotificationKind[] = [],
): Promise<number> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE notification_outbox SET read_at = now()
     WHERE workspace_id = $1 AND recipient_id = $2 AND read_at IS NULL AND NOT (kind = ANY($5::text[]))
       AND (($3::bigint[] IS NOT NULL AND id = ANY($3::bigint[])) OR ($4::bigint IS NOT NULL AND id <= $4::bigint))
     RETURNING id`,
    [ctx.workspaceId, recipientId, which.ids ?? null, which.upTo ?? null, hidden],
  );
  return rows.length;
}

/** Marks one of a person's notifications unread again. */
export async function markUnread(ctx: TenantCtx, recipientId: string, id: string): Promise<boolean> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE notification_outbox SET read_at = NULL
     WHERE workspace_id = $1 AND recipient_id = $2 AND id = $3::bigint AND read_at IS NOT NULL
     RETURNING id`,
    [ctx.workspaceId, recipientId, id],
  );
  return rows.length > 0;
}

export interface Preferences {
  digest: DigestSettingT;
  muted: NotificationKind[];
  lastDigestAt: string | null;
}

/** A person's choices in the workspace (the defaults when they made none). */
export async function preferences(ctx: TenantCtx, userId: string): Promise<Preferences> {
  const rows = await query<{ digest: DigestSettingT | null; muted: NotificationKind[] | null; last: Date | null }>(
    ctx.db,
    `SELECT p.digest, p.muted,
            (SELECT max(sent_at) FROM notification_digests d WHERE d.workspace_id = $1 AND d.recipient_id = $2) AS last
     FROM (SELECT $1::uuid AS workspace_id, $2::uuid AS user_id) who
     LEFT JOIN notification_preferences p ON p.workspace_id = who.workspace_id AND p.user_id = who.user_id`,
    [ctx.workspaceId, userId],
  );
  const row = rows[0];
  return { digest: row?.digest ?? "daily", muted: row?.muted ?? [], lastDigestAt: row?.last ? row.last.toISOString() : null };
}

/** The kinds each of these people muted in the workspace; people with no choices are left out. */
export async function mutedBy(ctx: TenantCtx, userIds: string[]): Promise<Map<string, Set<NotificationKind>>> {
  if (userIds.length === 0) return new Map();
  const rows = await query<{ user_id: string; muted: NotificationKind[] }>(
    ctx.db,
    `SELECT user_id, muted FROM notification_preferences
     WHERE workspace_id = $1 AND user_id = ANY($2::uuid[]) AND cardinality(muted) > 0`,
    [ctx.workspaceId, userIds],
  );
  return new Map(rows.map((row) => [row.user_id, new Set(row.muted)]));
}

/** Saves a person's choices; what the change leaves out stays as it was. */
export async function savePreferences(ctx: TenantCtx, userId: string, change: NotificationPreferencesChange): Promise<Preferences> {
  await query(
    ctx.db,
    `INSERT INTO notification_preferences (workspace_id, user_id, digest, muted)
     VALUES ($1, $2, coalesce($3, 'daily'), coalesce($4::text[], '{}'))
     ON CONFLICT (workspace_id, user_id) DO UPDATE
       SET digest = coalesce($3, notification_preferences.digest),
           muted = coalesce($4::text[], notification_preferences.muted),
           updated_at = now()`,
    [ctx.workspaceId, userId, change.digest ?? null, change.muted ? [...new Set(change.muted)].sort() : null],
  );
  return preferences(ctx, userId);
}

// --- the digest ---------------------------------------------------------------------------------

/** Who a digest goes to. */
export async function recipient(ctx: TenantCtx, userId: string): Promise<{ email: string; displayName: string } | null> {
  const rows = await query<{ email: string; display_name: string }>(
    ctx.db,
    "SELECT email, display_name FROM directory.users WHERE id = $1",
    [userId],
  );
  return rows[0] ? { email: rows[0].email, displayName: rows[0].display_name } : null;
}

/** What a person's next digest carries: unread notifications no digest has carried, written in
 * [since, until], oldest first, without the hidden kinds. */
export async function unsent(
  ctx: TenantCtx,
  recipientId: string,
  window: { since: string; until: string },
  hidden: NotificationKind[] = [],
  limit = 200,
): Promise<Notification[]> {
  const rows = await query<NotificationRow>(
    ctx.db,
    `SELECT ${COLUMNS}
     FROM notification_outbox n
     LEFT JOIN directory.users u ON u.id = n.actor_id
     WHERE n.workspace_id = $1 AND n.recipient_id = $2 AND n.read_at IS NULL AND n.digest_id IS NULL
       AND n.created_at >= $3::timestamptz AND n.created_at <= $4::timestamptz
       AND NOT (n.kind = ANY($5::text[]))
     ORDER BY n.id
     LIMIT $6`,
    [ctx.workspaceId, recipientId, window.since, window.until, hidden, limit],
  );
  return rows.map(toNotification);
}

/** Records a sent digest and the notifications it carried; returns the digest's id. */
export async function recordDigest(
  ctx: TenantCtx,
  recipientId: string,
  digest: { sentAt: string; messageId: string; ids: string[] },
): Promise<string> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `WITH made AS (
       INSERT INTO notification_digests (workspace_id, recipient_id, sent_at, message_id, items)
       VALUES ($1, $2, $3::timestamptz, $4, $5) RETURNING id
     )
     UPDATE notification_outbox SET digest_id = (SELECT id FROM made)
     WHERE workspace_id = $1 AND recipient_id = $2 AND id = ANY($6::bigint[]) AND digest_id IS NULL
     RETURNING digest_id::text AS id`,
    [ctx.workspaceId, recipientId, digest.sentAt, digest.messageId, digest.ids.length, digest.ids],
  );
  return rows[0]?.id ?? "";
}
