// The workspace's activity log (ADR 0007): newest first, 50 at a time, filtered by kind and period
// (./activity/filters, in the page's address), or one entity's history (`?kind=task&id=<id>`, the
// task drawer's link). Each event can show the values it changed.
//
// UI contract: heading "Activity", the list "Activity" with one item per event.
import { useEffect, useState } from "react";
import { keys } from "../cache/keys";
import { store } from "../cache/store";
import { useQuery } from "../cache/useQuery";
import { t } from "../i18n";
import { useRoute } from "../router";
import { ActivityFilters } from "./activity/ActivityFilters";
import { ActivityItem } from "./activity/ActivityItem";
import { fetchEvents } from "./activity/events";
import { apiPath, filterFrom, isFiltered } from "./activity/filters";
import { EmptyState, ErrorState, Loading } from "./states/States";
import { errorKind } from "./states/describeError";
import { nameOf, usePeople } from "./tasks/meta";

const PAGE = 50;

export function ActivityPage({ ws }: { ws: string }) {
  const route = useRoute();
  const filter = filterFrom(route.query);
  const filtered = isFiltered(filter);
  const [before, setBefore] = useState<string | null>(null);
  const people = usePeople(ws);
  const lookup = (userId: string) => nameOf(people, userId);

  // A new filter starts from the newest events.
  const signature = `${filter.kind}|${filter.period}|${filter.entityId}`;
  useEffect(() => setBefore(null), [signature]);

  const events = useQuery(keys.activityFiltered(ws, filter.kind, filter.period, filter.entityId, before), () =>
    fetchEvents(apiPath(ws, filter, before, PAGE)),
  );
  // Every page and filter of the log is one key family.
  const family = keys.activity(ws, null).family;
  const now = Date.now();

  const list = (events.data ?? []).filter(Boolean);
  return (
    <section className="page activity-page">
      <h1>{t("activity.title")}</h1>
      <ActivityFilters ws={ws} filter={filter} />
      <p className="activity-tools">
        <button type="button" onClick={() => void store.invalidate([family], ws)}>
          {t("activity.refresh")}
        </button>{" "}
        {before && (
          <button type="button" onClick={() => setBefore(null)}>
            {t("activity.newest")}
          </button>
        )}
        {events.status === "ready" && list.length > 0 && (
          <span className="muted"> {t("activity.page", { count: list.length })}</span>
        )}
      </p>
      {events.status === "error" &&
        (errorKind(events.error) === "forbidden" ? (
          <p className="muted">{t("activity.unavailable")}</p>
        ) : (
          <ErrorState error={events.error} ws={ws} families={[family]} />
        ))}
      {events.status === "loading" && <Loading />}
      <ul aria-label="Activity" className="activity">
        {list.map((event) => (
          <ActivityItem key={event.id} event={event} people={lookup} now={now} />
        ))}
      </ul>
      {list.length === PAGE && (
        <button type="button" onClick={() => setBefore(list[list.length - 1].id)}>
          {t("activity.older")}
        </button>
      )}
      {events.status === "ready" && list.length === 0 && (
        <EmptyState title={filtered ? t("activity.empty.filtered") : t("activity.empty")} />
      )}
    </section>
  );
}
