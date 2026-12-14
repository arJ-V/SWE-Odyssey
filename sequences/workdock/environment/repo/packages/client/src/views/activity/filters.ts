// The Activity page's filters and how they live in its address: `?kind=<entity>&period=<p>` and,
// for one entity's history, `&id=<entity id>` (the drawer's "Show the full history" link). The API
// filters (GET /api/w/:ws/activity: entity, entityId, since, before, limit); the page asks for a
// page at a time and pages by the last event's id.
import { DURATION, idsWithPrefix, isoBefore } from "../../i18n";

export const PERIODS = ["all", "day", "week", "month"] as const;
export type Period = (typeof PERIODS)[number];

const PERIOD_MS: Record<Exclude<Period, "all">, number> = {
  day: DURATION.day,
  week: 7 * DURATION.day,
  month: 30 * DURATION.day,
};

export interface ActivityFilter {
  kind: string | null;
  period: Period;
  entityId: string | null;
}

export const NO_FILTER: ActivityFilter = { kind: null, period: "all", entityId: null };

/** The kinds the Kind filter offers: those the catalog has words for, in its order. */
export function knownKinds(): string[] {
  return idsWithPrefix("activity.kinds.").map((id) => id.slice("activity.kinds.".length));
}

const KIND = /^[a-z_]+$/;

/** The filter an address asks for; anything the API would refuse is dropped. */
export function filterFrom(query: URLSearchParams): ActivityFilter {
  const kind = query.get("kind");
  const period = query.get("period");
  const id = query.get("id");
  const validKind = kind && KIND.test(kind) ? kind : null;
  return {
    kind: validKind,
    period: (PERIODS as readonly string[]).includes(period ?? "") ? (period as Period) : "all",
    // One entity's history needs its kind; an id is at most 64 characters (ActivityQuery).
    entityId: validKind && id && id.length <= 64 ? id : null,
  };
}

/** The address of the Activity page with a filter. */
export function activityPath(ws: string, filter: ActivityFilter): string {
  const params = new URLSearchParams();
  if (filter.kind) params.set("kind", filter.kind);
  if (filter.period !== "all") params.set("period", filter.period);
  if (filter.kind && filter.entityId) params.set("id", filter.entityId);
  const search = params.toString();
  return `/w/${encodeURIComponent(ws)}/activity${search ? `?${search}` : ""}`;
}

export function isFiltered(filter: ActivityFilter): boolean {
  return filter.kind !== null || filter.period !== "all" || filter.entityId !== null;
}

/** The API path for a page of events: newest first, `limit` of them, before an event id. The
 * period's start is worked out when the page is fetched, so "last 24 hours" means from now. */
export function apiPath(ws: string, filter: ActivityFilter, before: string | null, limit: number): string {
  const params = new URLSearchParams({ limit: String(limit) });
  if (before) params.set("before", before);
  if (filter.kind) params.set("entity", filter.kind);
  if (filter.kind && filter.entityId) params.set("entityId", filter.entityId);
  if (filter.period !== "all") params.set("since", isoBefore(PERIOD_MS[filter.period]));
  return `/api/w/${ws}/activity?${params.toString()}`;
}
