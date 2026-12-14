// The Inbox button and its panel: the unread count (asked for every minute while the app is open),
// and, when opened, the newest notifications with "Mark all read" and a way to the Inbox page.
import { useEffect, useRef, useState } from "react";
import type { Me, Notification } from "@workdock/shared";
import { Link } from "../../router";
import { NotificationItem } from "./NotificationItem";
import { useInbox, useInboxCount, useMarkRead } from "./inboxApi";

function InboxPanel({ ws, latestId, onClose }: { ws: string; latestId: string | null; onClose: () => void }) {
  const recent = useInbox(ws, "recent", null, null);
  const markRead = useMarkRead(ws);
  const list = (recent.data ?? []).filter(Boolean);
  const unread = list.some((n) => n.readAt === null);

  function open(n: Notification) {
    if (n.readAt === null) void markRead.run({ ids: [n.id] });
    onClose();
  }

  return (
    <div role="dialog" aria-label="Inbox" aria-modal="false" className="inbox-panel">
      <div className="inbox-head">
        <h2>Inbox</h2>
        <button
          type="button"
          disabled={!latestId || !unread || markRead.pending}
          onClick={() => latestId && void markRead.run({ upTo: latestId })}
        >
          Mark all read
        </button>
      </div>
      {recent.status === "error" && <p className="error">The Inbox could not be loaded.</p>}
      {recent.status === "ready" && list.length === 0 && <p className="muted">Nothing here yet. You hear when someone mentions you, assigns you a task, or changes a project you watch.</p>}
      <ul aria-label="Inbox items" className="notifications">
        {list.map((n) => (
          <NotificationItem key={n.id} ws={ws} notification={n} onOpen={open} />
        ))}
      </ul>
      <p className="inbox-foot">
        <Link to={`/w/${ws}/inbox`} onClick={onClose}>
          Open the Inbox
        </Link>
        <Link to={`/w/${ws}/inbox?settings`} onClick={onClose}>
          Settings
        </Link>
      </p>
    </div>
  );
}

export function InboxButton({ ws }: { ws: string; me: Me }) {
  const [open, setOpen] = useState(false);
  const count = useInboxCount(ws);
  const unread = count.data?.unread ?? 0;
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => setOpen(false), [ws]);

  return (
    <div className="inbox" ref={box}>
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={unread ? `Inbox, ${unread} unread` : "Inbox"}
        onClick={() => setOpen((was) => !was)}
      >
        Inbox{unread > 0 && <span className="badge" aria-hidden="true">{unread > 99 ? "99+" : unread}</span>}
      </button>
      {open && <InboxPanel ws={ws} latestId={count.data?.latestId ?? null} onClose={() => setOpen(false)} />}
    </div>
  );
}
