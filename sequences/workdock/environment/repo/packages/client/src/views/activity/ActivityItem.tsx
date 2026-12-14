// One event of the activity log: when, who, what in words, `via` what (a macro run, a template, a
// token), and on request the values it changed ("Details": a table of field, before, after).
import { useState } from "react";
import type { ActivityEvent } from "@workdock/shared";
import { formatDateTime, formatWhen, t } from "../../i18n";
import { actorOf, changes, sentence } from "./describe";

export function ActivityItem({
  event,
  people,
  now,
  compact = false,
}: {
  event: ActivityEvent;
  people?: (userId: string) => string | null;
  now: number;
  /** In the drawer's history: no kind, and the details open in place. */
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const fields = open ? changes(event, people) : [];
  const what = sentence(event);
  return (
    <li className={compact ? "activity-item compact" : "activity-item"}>
      <div className="activity-line">
        <time dateTime={event.at} title={formatDateTime(event.at)}>
          {compact ? formatWhen(event.at, now) : formatDateTime(event.at)}
        </time>{" "}
        <span className="who">{actorOf(event)}</span> <span>{what}</span>
        {event.via && <span className="muted"> {t("activity.via", { via: event.via })}</span>}{" "}
        <button
          type="button"
          className="link-button"
          aria-expanded={open}
          aria-label={`${open ? t("activity.details.hide") : t("activity.details")}: ${what}`}
          onClick={() => setOpen(!open)}
        >
          {open ? t("activity.details.hide") : t("activity.details")}
        </button>
      </div>
      {open &&
        (fields.length === 0 ? (
          <p className="muted">{t("activity.details.nothing")}</p>
        ) : (
          <table className="activity-details" aria-label={t("activity.details.of", { what })}>
            <thead>
              <tr>
                <th>{t("activity.details.field")}</th>
                <th>{t("activity.details.before")}</th>
                <th>{t("activity.details.after")}</th>
              </tr>
            </thead>
            <tbody>
              {fields.map((change) => (
                <tr key={change.field}>
                  <th scope="row">{change.label}</th>
                  <td>{change.before}</td>
                  <td>{change.after}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </li>
  );
}
