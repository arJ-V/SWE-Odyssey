// The digest job's one look across workspaces (docs/adr/0012-notifications.md): which people have a
// digest due, and in which workspace. Everything else the job reads and writes goes through the
// repositories, one workspace and one person at a time, in a transaction of its own.
import { pool, query } from "./pool.js";

export interface DueDigest {
  workspaceId: string;
  recipientId: string;
  /** The oldest notification the digest will carry. */
  oldest: Date;
  pending: number;
}

export interface DigestWindow {
  /** The job's clock (ISO 8601): what "now" is for this run. */
  now: string;
  /** Notifications younger than this are left for the next run: the person may still read them in
   * the app. */
  quietMinutes: number;
  /** Notifications older than this are never mailed: a digest is about the last few days. */
  windowDays: number;
  /** A person gets at most one digest per workspace in this many hours. */
  gapHours: number;
}

/**
 * The people with a digest due: unread notifications no digest carried, inside the window, for a
 * person who is still a member, has not turned the digest off, and got no digest for that workspace
 * within the gap. Ordered by workspace, then person.
 */
export async function dueDigests(w: DigestWindow): Promise<DueDigest[]> {
  const rows = await query<{ workspace_id: string; recipient_id: string; oldest: Date; pending: number }>(
    pool,
    `SELECT n.workspace_id, n.recipient_id, min(n.created_at) AS oldest, count(*)::int AS pending
     FROM notification_outbox n
     JOIN memberships m ON m.workspace_id = n.workspace_id AND m.user_id = n.recipient_id
     LEFT JOIN notification_preferences p ON p.workspace_id = n.workspace_id AND p.user_id = n.recipient_id
     WHERE n.read_at IS NULL AND n.digest_id IS NULL
       AND n.created_at <= $1::timestamptz - make_interval(mins => $2)
       AND n.created_at >= $1::timestamptz - make_interval(days => $3)
       AND coalesce(p.digest, 'daily') = 'daily'
       AND NOT EXISTS (SELECT 1 FROM notification_digests d
                       WHERE d.workspace_id = n.workspace_id AND d.recipient_id = n.recipient_id
                         AND d.sent_at > $1::timestamptz - make_interval(hours => $4))
     GROUP BY n.workspace_id, n.recipient_id
     ORDER BY n.workspace_id, n.recipient_id`,
    [w.now, w.quietMinutes, w.windowDays, w.gapHours],
  );
  return rows.map((row) => ({ workspaceId: row.workspace_id, recipientId: row.recipient_id, oldest: row.oldest, pending: row.pending }));
}

/** The database's clock: a run without its own clock uses it, like every `now()` the app writes. */
export async function databaseNow(): Promise<Date> {
  const rows = await query<{ now: Date }>(pool, "SELECT now() AS now");
  return rows[0].now;
}

// One job at a time: a session-level advisory lock, held on a connection of its own for the run.
const LOCK = "workdock.notification_digests";

/** Runs `fn` holding the digest lock; throws at once when another run holds it. */
export async function withDigestLock<T>(fn: () => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    const rows = await query<{ locked: boolean }>(client, "SELECT pg_try_advisory_lock(hashtext($1)) AS locked", [LOCK]);
    if (rows[0]?.locked !== true) throw new Error("another worker is sending digests now");
    try {
      return await fn();
    } finally {
      await query(client, "SELECT pg_advisory_unlock(hashtext($1))", [LOCK]);
    }
  } finally {
    client.release();
  }
}
