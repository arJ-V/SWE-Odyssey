// The drawer's "History": the activity log's events for this task (kind "task", its id), newest
// first, the ten latest, and a link to the whole history on the Activity page. Shown only to roles
// that may read the activity log (`activity.read`).
import type { Task } from "@workdock/shared";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { t } from "../../i18n";
import { Link } from "../../router";
import { ActivityItem } from "../activity/ActivityItem";
import { fetchEvents } from "../activity/events";
import { activityPath, apiPath } from "../activity/filters";
import { errorKind } from "../states/describeError";
import { ErrorState, Loading } from "../states/States";

const LATEST = 10;

export function TaskHistory({ ws, task, people }: { ws: string; task: Task; people: (userId: string) => string | null }) {
  const filter = { kind: "task", period: "all" as const, entityId: task.id };
  const events = useQuery(keys.activityFiltered(ws, "task", "all", task.id, null), () =>
    fetchEvents(apiPath(ws, filter, null, LATEST)),
  );
  const list = (events.data ?? []).filter(Boolean);
  const now = Date.now();

  return (
    <section className="drawer-section task-history" aria-label={t("drawer.history")}>
      <h3>{t("drawer.history")}</h3>
      {events.status === "loading" && <Loading />}
      {events.status === "error" &&
        (errorKind(events.error) === "forbidden" ? (
          <p className="muted">{t("drawer.history.unavailable")}</p>
        ) : (
          <ErrorState error={events.error} ws={ws} families={["activity.list"]} />
        ))}
      {events.status === "ready" && list.length === 0 && <p className="muted">{t("drawer.history.empty")}</p>}
      <ul aria-label={t("drawer.history.list")} className="activity compact">
        {list.map((event) => (
          <ActivityItem key={event.id} event={event} people={people} now={now} compact />
        ))}
      </ul>
      {list.length > 0 && <Link to={activityPath(ws, filter)}>{t("drawer.history.more")}</Link>}
    </section>
  );
}
