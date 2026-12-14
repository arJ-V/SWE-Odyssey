// The Inbox page (`/w/<slug>/inbox`, docs/adr/0012-notifications.md): the person's notifications in
// this workspace, unread or all, of one kind or every kind, 30 at a time; marking read and unread;
// and their settings (`?settings` opens the page at them).
import { useEffect, useRef, useState } from "react";
import { NOTIFICATION_KIND_LABELS, type Me, type Notification, type NotificationKind } from "@workdock/shared";
import { store } from "../cache/store";
import { keys } from "../cache/keys";
import { useRoute } from "../router";
import { NotificationItem } from "./inbox/NotificationItem";
import { InboxSettings, offeredKinds } from "./inbox/InboxSettings";
import { useInbox, useInboxCount, useMarkRead, useMarkUnread } from "./inbox/inboxApi";

const PAGE = 30;

export function InboxPage({ ws, me }: { ws: string; me: Me }) {
  const route = useRoute();
  const [show, setShow] = useState<"unread" | "all">("unread");
  const [kind, setKind] = useState<NotificationKind | "">("");
  const [before, setBefore] = useState<string | null>(null);
  const count = useInboxCount(ws);
  const page = useInbox(ws, show, kind || null, before);
  const markRead = useMarkRead(ws);
  const markUnread = useMarkUnread(ws);
  const settings = useRef<HTMLDivElement>(null);
  const kinds = offeredKinds(me, ws);
  const list = (page.data ?? []).filter(Boolean);
  const unread = count.data?.unread ?? 0;

  useEffect(() => {
    if (route.query.has("settings")) settings.current?.scrollIntoView();
  }, [route.query]);

  // Coming back to the page shows what arrived meanwhile.
  useEffect(() => {
    void store.invalidate([keys.inboxCount(ws).family], ws);
  }, [ws]);

  function open(n: Notification) {
    if (n.readAt === null) void markRead.run({ ids: [n.id] });
  }

  function choose(next: "unread" | "all") {
    setShow(next);
    setBefore(null);
  }

  const empty =
    show === "unread"
      ? kind
        ? `Nothing unread of this kind.`
        : "You are all caught up."
      : kind
        ? "Nothing of this kind yet."
        : "Nothing here yet. You hear when someone mentions you, assigns you a task, comments on your task, changes your role, or archives a project you watch.";

  return (
    <section className="page inbox-page">
      <h1>Inbox</h1>
      <div className="inbox-controls">
        <div role="tablist" aria-label="Inbox filter">
          <button role="tab" aria-selected={show === "unread"} onClick={() => choose("unread")}>
            Unread{unread > 0 ? ` (${unread})` : ""}
          </button>
          <button role="tab" aria-selected={show === "all"} onClick={() => choose("all")}>
            All
          </button>
        </div>
        <label>
          Kind{" "}
          <select
            value={kind}
            onChange={(event) => {
              setKind(event.target.value as NotificationKind | "");
              setBefore(null);
            }}
          >
            <option value="">Every kind</option>
            {kinds.map((k) => (
              <option key={k} value={k}>
                {NOTIFICATION_KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          disabled={!unread || !count.data?.latestId || markRead.pending}
          onClick={() => count.data?.latestId && void markRead.run({ upTo: count.data.latestId })}
        >
          Mark all read
        </button>
      </div>
      {page.status === "error" && <p className="error">The Inbox could not be loaded.</p>}
      <ul aria-label="Inbox items" className="notifications">
        {list.map((n) => (
          <NotificationItem
            key={n.id}
            ws={ws}
            notification={n}
            onOpen={open}
            actions={
              n.readAt === null ? (
                <button type="button" onClick={() => void markRead.run({ ids: [n.id] })}>
                  Mark read
                </button>
              ) : (
                <button type="button" onClick={() => void markUnread.run(n.id)}>
                  Mark unread
                </button>
              )
            }
          />
        ))}
      </ul>
      {page.status === "ready" && list.length === 0 && <p className="muted">{before ? "No older notifications." : empty}</p>}
      <p>
        {before && (
          <button type="button" onClick={() => setBefore(null)}>
            Newest
          </button>
        )}{" "}
        {list.length === PAGE && (
          <button type="button" onClick={() => setBefore(list[list.length - 1].id)}>
            Older
          </button>
        )}
      </p>
      <div ref={settings}>
        <InboxSettings ws={ws} me={me} />
      </div>
    </section>
  );
}
