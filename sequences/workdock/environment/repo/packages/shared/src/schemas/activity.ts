// The activity log as the API answers it (GET /api/w/:ws/activity, docs/adr/0007-activity-log.md).
import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Timestamp, Uuid } from "./common.js";

/** One change in a workspace: who made it (null for the system), what it was, and the values. */
export const ActivityEventSchema = Type.Object({
  type: Type.Literal("activity_event"),
  id: Type.String(),
  at: Timestamp,
  actorId: Nullable(Uuid),
  actorName: Nullable(Type.String()),
  action: Type.String(),
  via: Nullable(Type.String()),
  viaId: Nullable(Type.String()),
  entity: Type.String(),
  entityId: Nullable(Type.String()),
  key: Nullable(Type.String()),
  before: Type.Unknown(),
  after: Type.Unknown(),
});

export const ActivityQuery = Type.Object({
  /** Only events at or after this time (ISO 8601). */
  since: Type.Optional(Type.String({ format: "date-time" })),
  /** Only events before this event id (paging: pass the last id of the previous page). */
  before: Type.Optional(Type.String({ pattern: "^[0-9]+$" })),
  entity: Type.Optional(Type.String({ pattern: "^[a-z_]+$" })),
  entityId: Type.Optional(Type.String({ maxLength: 64 })),
  limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 200 })),
});

export type ActivityEvent = Static<typeof ActivityEventSchema>;
export type ActivityQueryT = Static<typeof ActivityQuery>;

/** What the dispatcher and the recording routes write (packages/api/src/repos/activity.ts). */
export interface ActivityRecord {
  actorId: string | null;
  action: string;
  via?: string | null;
  viaId?: string | null;
  entity: string;
  entityId?: string | null;
  key?: string | null;
  before?: unknown;
  after?: unknown;
  detail?: unknown;
}
