// Notifications (docs/adr/0012-notifications.md): what the API answers for a person's Inbox, the
// choices they make about it, and who watches a project. A notification tells one person about one
// change someone else made; it is written when the change is, and reads like a message afterwards.
import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Timestamp, Uuid } from "./common.js";
import { RoleSchema } from "./member.js";

/** The kinds, in the order the Inbox's filter and the preferences list them. */
export const NOTIFICATION_KINDS = [
  "mention",
  "assigned",
  "comment",
  "project_archived",
  "project_restored",
  "role_changed",
] as const;

export type NotificationKind = (typeof NOTIFICATION_KINDS)[number];

export const NotificationKindName = Type.Union(NOTIFICATION_KINDS.map((kind) => Type.Literal(kind)));

/**
 * The kinds that come from an extension rather than from core: they are not shown, nor mailed,
 * while that extension is switched off in the workspace, and are there again when it is on.
 */
export const NOTIFICATION_KIND_EXTENSION: Partial<Record<NotificationKind, string>> = {
  mention: "comments",
  comment: "comments",
};

/** A notification in the person's Inbox. */
export const NotificationSchema = Type.Object({
  type: Type.Literal("notification"),
  /** Increasing: a newer notification has a larger id (paging: `before`). */
  id: Type.String(),
  kind: NotificationKindName,
  /** Who made the change; null for the system. */
  actorId: Nullable(Uuid),
  /** Their current display name; null for the system. */
  actorName: Nullable(Type.String()),
  /** The command or route that made the change, as the activity log names it. */
  action: Type.String(),
  /** What changed: `project`, `task`, `comment` or `membership`, and its id. */
  entity: Type.String(),
  entityId: Uuid,
  projectId: Nullable(Uuid),
  /** The project's key when the notification was written. */
  projectKey: Nullable(Type.String()),
  taskId: Nullable(Uuid),
  /** The task's title or the project's name when the notification was written. */
  title: Type.String(),
  /** The start of the comment, for mentions and comments; empty otherwise. */
  excerpt: Type.String(),
  /** A role change: the role before and after. */
  roleBefore: Nullable(RoleSchema),
  roleAfter: Nullable(RoleSchema),
  createdAt: Timestamp,
  /** When the person read it (in the app); null while unread. */
  readAt: Nullable(Timestamp),
  /** Whether a digest email carried it. */
  mailed: Type.Boolean(),
});

export const NotificationListQuery = Type.Object({
  /** Only unread notifications. */
  unread: Type.Optional(Type.Boolean()),
  /** Only these kinds (comma-separated). */
  kinds: Type.Optional(Type.String({ pattern: "^[a-z_]+(,[a-z_]+)*$" })),
  /** Only notifications older than this id (paging: pass the last id of the previous page). */
  before: Type.Optional(Type.String({ pattern: "^[0-9]+$" })),
  limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 100 })),
});

/** How many notifications the person has not read in a workspace (the Inbox button's count). */
export const NotificationCountSchema = Type.Object({
  type: Type.Literal("notification_count"),
  /** The workspace's slug: one count per workspace. */
  id: Type.String(),
  unread: Type.Integer({ minimum: 0 }),
  /** The id of the newest notification, read or not; null when there is none. */
  latestId: Nullable(Type.String()),
});

/** Marks notifications read: these ids, or every notification up to and including `upTo`. */
export const NotificationReadBody = Type.Object(
  {
    ids: Type.Optional(Type.Array(Type.String({ pattern: "^[0-9]+$" }), { minItems: 1, maxItems: 200 })),
    upTo: Type.Optional(Type.String({ pattern: "^[0-9]+$" })),
  },
  { additionalProperties: false },
);

export const DigestSetting = Type.Union([Type.Literal("daily"), Type.Literal("off")]);

/** A person's choices about notifications in one workspace. */
export const NotificationPreferencesSchema = Type.Object({
  type: Type.Literal("notification_preferences"),
  /** The workspace's slug: one set of choices per workspace. */
  id: Type.String(),
  /** "daily": a digest of what was not read in the app; "off": no email. */
  digest: DigestSetting,
  /** Kinds the person does not want at all. */
  muted: Type.Array(NotificationKindName),
  /** When the last digest was sent to the person for this workspace; null if never. */
  lastDigestAt: Nullable(Timestamp),
});

export const NotificationPreferencesBody = Type.Object(
  {
    digest: Type.Optional(DigestSetting),
    muted: Type.Optional(Type.Array(NotificationKindName, { maxItems: 6 })),
  },
  { additionalProperties: false },
);

/** Whether the person watches a project, and how many people do. */
export const ProjectWatchSchema = Type.Object({
  type: Type.Literal("project_watch"),
  /** The project's id: one watch state per project. */
  id: Uuid,
  projectKey: Type.String(),
  projectName: Type.String(),
  watching: Type.Boolean(),
  watchers: Type.Integer({ minimum: 0 }),
});

export const WatchParams = Type.Object({ ws: Type.String(), projectId: Uuid });

export type Notification = Static<typeof NotificationSchema>;
export type NotificationCount = Static<typeof NotificationCountSchema>;
export type NotificationListQueryT = Static<typeof NotificationListQuery>;
export type NotificationPreferences = Static<typeof NotificationPreferencesSchema>;
export type NotificationPreferencesChange = Static<typeof NotificationPreferencesBody>;
export type ProjectWatch = Static<typeof ProjectWatchSchema>;
export type DigestSettingT = Static<typeof DigestSetting>;

export function isNotificationKind(value: unknown): value is NotificationKind {
  return typeof value === "string" && (NOTIFICATION_KINDS as readonly string[]).includes(value);
}

/** The kinds of a `kinds` query parameter, unknown names dropped; null when it names none. */
export function kindsOf(list: string | undefined): NotificationKind[] | null {
  if (!list) return null;
  const kinds = [...new Set(list.split(","))].filter(isNotificationKind);
  return kinds.length ? kinds : null;
}
