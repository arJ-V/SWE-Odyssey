// owns: activity_events, directory.users
// The activity log (docs/adr/0007-activity-log.md). The dispatcher (extensions/host.ts) and the
// routes that change data write it through record(); the Activity page, `GET /api/w/:ws/activity`
// and `dockctl activity` read it.
import type { ActivityEvent, ActivityQueryT, ActivityRecord } from "@workdock/shared";
import { followChange } from "../changes/follow.js";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface EventRow {
  id: string;
  at: Date;
  actor_id: string | null;
  actor_name: string | null;
  action: string;
  via: string | null;
  via_id: string | null;
  entity: string;
  entity_id: string | null;
  key: string | null;
  before: unknown;
  after: unknown;
}

function toEvent(row: EventRow): ActivityEvent {
  return {
    type: "activity_event",
    id: String(row.id),
    at: row.at.toISOString(),
    actorId: row.actor_id,
    actorName: row.actor_name,
    action: row.action,
    via: row.via,
    viaId: row.via_id,
    entity: row.entity,
    entityId: row.entity_id,
    key: row.key,
    before: row.before ?? null,
    after: row.after ?? null,
  };
}

/** JSON for a jsonb parameter: undefined is SQL NULL, anything else (null included) is JSON. */
function json(value: unknown): string | null {
  return value === undefined ? null : JSON.stringify(value);
}

/** Records one event in the context's workspace, in the context's transaction, and offers it to
 * what follows the log (the search index, notifications). */
export async function record(ctx: TenantCtx, event: ActivityRecord): Promise<void> {
  await query(
    ctx.db,
    `INSERT INTO activity_events (workspace_id, actor_id, action, via, via_id, entity, entity_id, key, before, after, detail)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10::jsonb, $11::jsonb)`,
    [
      ctx.workspaceId,
      event.actorId,
      event.action,
      event.via ?? null,
      event.viaId ?? null,
      event.entity,
      event.entityId ?? null,
      event.key ?? null,
      json(event.before),
      json(event.after),
      json(event.detail),
    ],
  );
  // Search and notifications follow what is recorded, in the same transaction (changes/follow.ts).
  await followChange(ctx, event);
}

const DEFAULT_LIMIT = 50;

/** The workspace's events, newest first. */
export async function list(ctx: TenantCtx, filter: ActivityQueryT = {}): Promise<ActivityEvent[]> {
  const conditions = ["e.workspace_id = $1"];
  const params: unknown[] = [ctx.workspaceId];
  const add = (sql: string, value: unknown) => {
    params.push(value);
    conditions.push(sql.replace("?", "$" + params.length));
  };
  if (filter.since) add("e.at >= ?::timestamptz", filter.since);
  if (filter.before) add("e.id < ?::bigint", filter.before);
  if (filter.entity) add("e.entity = ?", filter.entity);
  if (filter.entityId) add("e.entity_id = ?", filter.entityId);
  params.push(filter.limit ?? DEFAULT_LIMIT);
  const rows = await query<EventRow>(
    ctx.db,
    `SELECT e.id, e.at, e.actor_id, u.display_name AS actor_name, e.action, e.via, e.via_id, e.entity,
            e.entity_id, e.key, e.before, e.after
     FROM activity_events e
     LEFT JOIN directory.users u ON u.id = e.actor_id
     WHERE ${conditions.join(" AND ")}
     ORDER BY e.at DESC, e.id DESC
     LIMIT $${params.length}`,
    params,
  );
  return rows.map(toEvent);
}
