// Query keys. Every key belongs to a family; writes declare the families they invalidate, and the
// store refetches the active queries of those families in the current workspace (ADR 0004).
export const FAMILIES = [
  "me",
  "workspace",
  "projects.list",
  "projects.detail",
  "tasks.byProject",
  "tasks.mine",
  "members.list",
  "tokens.list",
  "comments.list",
  "templates.list",
  "notifications.list",
  "notifications.preferences",
  "search.results",
  "labels.list",
  "macros.list",
  "activity.list",
] as const;

export type Family = (typeof FAMILIES)[number];

export interface QueryKey {
  family: Family;
  ws: string | null;
  params: readonly (string | number | boolean | null)[];
}

function key(family: Family, ws: string | null, ...params: QueryKey["params"]): QueryKey {
  return { family, ws, params };
}

export const keys = {
  me: () => key("me", null),
  workspace: (ws: string) => key("workspace", ws),
  projectsList: (ws: string, status: "active" | "archived") => key("projects.list", ws, status),
  projectDetail: (ws: string, projectKey: string) => key("projects.detail", ws, projectKey),
  tasksByProject: (ws: string, projectId: string) => key("tasks.byProject", ws, projectId),
  tasksMine: (ws: string) => key("tasks.mine", ws),
  membersList: (ws: string) => key("members.list", ws),
  /** API tokens: the person's own ("mine") or the workspace's ("all"); the requests of one token. */
  tokensList: (ws: string, owner: "mine" | "all", inactive: boolean) => key("tokens.list", ws, owner, inactive),
  tokenRequests: (ws: string, tokenId: string) => key("tokens.list", ws, "requests", tokenId),
  /** A page of the workspace's access log, all requests or one kind of authentication. */
  accessLog: (ws: string, auth: "session" | "token" | null, before: string | null) =>
    key("tokens.list", ws, "access", auth, before),
  /** A task's discussion, a project's comment counts, and the comments that mention the person. */
  commentThread: (ws: string, taskId: string) => key("comments.list", ws, "thread", taskId),
  commentCounts: (ws: string, projectId: string) => key("comments.list", ws, "counts", projectId),
  commentMentions: (ws: string) => key("comments.list", ws, "mentions"),
  templatesList: (ws: string) => key("templates.list", ws),
  /** The Inbox: a page of notifications (unread or all, some kinds or every kind; "recent" is the
   * Inbox panel's short list), and the unread count. */
  inbox: (ws: string, show: "unread" | "all" | "recent", kinds: string | null, before: string | null) =>
    key("notifications.list", ws, "inbox", show, kinds, before),
  inboxCount: (ws: string) => key("notifications.list", ws, "count"),
  /** The person's notification choices, the projects they watch, and one project's watch state. */
  notificationPreferences: (ws: string) => key("notifications.preferences", ws),
  watching: (ws: string) => key("notifications.preferences", ws, "watching"),
  projectWatch: (ws: string, projectId: string) => key("notifications.preferences", ws, "watch", projectId),
  /** A page of search results, and the palette's few hits for what is typed. */
  search: (ws: string, q: string, kinds: string | null, archived: boolean, offset: number) =>
    key("search.results", ws, q, kinds, archived, offset),
  paletteSearch: (ws: string, q: string) => key("search.results", ws, "palette", q),
  /** A page of the activity log narrowed by the Activity page's filters (a kind of entity, a
   * period, one entity's id); a task's history in the task drawer is kind "task" with its id. */
  activityFiltered: (ws: string, kind: string | null, period: string, entityId: string | null, before: string | null) =>
    key("activity.list", ws, "filtered", kind, period, entityId, before),
  labelsList: (ws: string) => key("labels.list", ws),
  macrosList: (ws: string) => key("macros.list", ws),
  /** A page of the activity log: the newest events, or those before an event id. */
  activity: (ws: string, before: string | null) => key("activity.list", ws, before),
};

export function keyId(queryKey: QueryKey): string {
  return JSON.stringify([queryKey.family, queryKey.ws, ...queryKey.params]);
}
