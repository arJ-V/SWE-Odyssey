// The Inbox's reads and writes (docs/adr/0012-notifications.md), through the app's HTTP layer and
// the house cache. Views use these hooks, so every Inbox view reads the same queries and every
// write refreshes all of them.
import { useEffect } from "react";
import type { Notification, NotificationCount, NotificationPreferences, NotificationPreferencesChange, ProjectWatch } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { store } from "../../cache/store";
import { useMutation } from "../../cache/useMutation";
import { useQuery } from "../../cache/useQuery";

/** How often the unread count is asked for while the app is open (the app keeps no connection open). */
export const COUNT_EVERY_MS = 60_000;

const base = (ws: string) => `/api/w/${encodeURIComponent(ws)}`;

export function useInboxCount(ws: string) {
  const count = useQuery(keys.inboxCount(ws), () => http.get<NotificationCount>(`${base(ws)}/notifications/count`));
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === "visible") void store.invalidate([keys.inboxCount(ws).family], ws);
    };
    const timer = window.setInterval(refresh, COUNT_EVERY_MS);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [ws]);
  return count;
}

export function inboxPath(ws: string, show: "unread" | "all" | "recent", kinds: string | null, before: string | null): string {
  const params = new URLSearchParams();
  if (show === "unread") params.set("unread", "true");
  if (kinds) params.set("kinds", kinds);
  if (before) params.set("before", before);
  params.set("limit", show === "recent" ? "8" : "30");
  return `${base(ws)}/notifications?${params}`;
}

export function useInbox(ws: string, show: "unread" | "all" | "recent", kinds: string | null, before: string | null) {
  return useQuery(keys.inbox(ws, show, kinds, before), () => http.get<Notification[]>(inboxPath(ws, show, kinds, before)));
}

/** Marking read: some notifications by id, or everything up to the newest one seen. */
export function useMarkRead(ws: string) {
  return useMutation({
    request: (which: { ids: string[] } | { upTo: string }) => http.post<NotificationCount>(`${base(ws)}/notifications/read`, which),
    invalidates: ["notifications.list"],
  });
}

export function useMarkUnread(ws: string) {
  return useMutation({
    request: (id: string) => http.post<NotificationCount>(`${base(ws)}/notifications/${encodeURIComponent(id)}/unread`, {}),
    invalidates: ["notifications.list"],
  });
}

export function usePreferences(ws: string) {
  return useQuery(keys.notificationPreferences(ws), () =>
    http.get<NotificationPreferences>(`${base(ws)}/notifications/preferences`),
  );
}

export function useSavePreferences(ws: string) {
  return useMutation({
    request: (change: NotificationPreferencesChange) =>
      http.patch<NotificationPreferences>(`${base(ws)}/notifications/preferences`, change),
    invalidates: ["notifications.preferences"],
  });
}

export function useWatching(ws: string) {
  return useQuery(keys.watching(ws), () => http.get<ProjectWatch[]>(`${base(ws)}/watching`));
}

export function useProjectWatch(ws: string, projectId: string | undefined) {
  return useQuery(keys.projectWatch(ws, projectId ?? "-"), () =>
    projectId ? http.get<ProjectWatch>(`${base(ws)}/projects/${projectId}/watch`) : Promise.resolve(null),
  );
}

/** Watching and not watching a project. */
export function useSetWatch(ws: string) {
  return useMutation({
    request: ({ projectId, watch }: { projectId: string; watch: boolean }) =>
      watch
        ? http.put<ProjectWatch>(`${base(ws)}/projects/${projectId}/watch`, {})
        : http.delete<ProjectWatch>(`${base(ws)}/projects/${projectId}/watch`),
    invalidates: ["notifications.preferences"],
  });
}
