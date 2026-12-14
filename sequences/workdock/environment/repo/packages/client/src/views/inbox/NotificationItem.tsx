// One notification, as the Inbox panel and the Inbox page show it: the sentence (with the parts in
// their own elements), where it happened, when, and the comment's start for mentions and comments.
// Opening it marks it read and goes where it leads.
import type { ReactNode } from "react";
import { notificationLine, notificationPath, notificationSentence, type Notification } from "@workdock/shared";
import { navigate } from "../../router";
import { ago, fullTime } from "./time";

export function NotificationItem({
  ws,
  notification: n,
  onOpen,
  actions,
}: {
  ws: string;
  notification: Notification;
  /** Called before going where the notification leads (to mark it read). */
  onOpen: (n: Notification) => void;
  actions?: ReactNode;
}) {
  const line = notificationLine(n);
  const path = notificationPath(ws, n);
  const unread = n.readAt === null;
  return (
    <li className={unread ? "notification unread" : "notification"} aria-label={notificationSentence(n)}>
      <a
        href={path}
        className="notification-main"
        onClick={(event) => {
          if (event.button !== 0 || event.metaKey || event.ctrlKey) return;
          event.preventDefault();
          onOpen(n);
          navigate(path);
        }}
      >
        {unread && <span className="dot" aria-hidden="true" />}
        <span className="sentence">
          <span className="who">{line.who}</span> {line.did}{" "}
          {n.kind === "role_changed" ? <strong>{line.what}</strong> : <span className="what">“{line.what}”</span>}
          {line.after}
        </span>
        {line.where && <span className="key">{line.where}</span>}
        <time dateTime={n.createdAt} title={fullTime(n.createdAt)}>
          {ago(n.createdAt)}
        </time>
        {line.quote && <span className="quote">{line.quote}</span>}
      </a>
      {actions && <span className="notification-actions">{actions}</span>}
    </li>
  );
}
