// The Activity page's filter bar: "Kind" (Everything, Tasks, Projects, ...) and "Period" (Any time,
// the last day, week or month), and "Clear filters". Filters live in the page's address, so a
// filtered log can be linked to; changing one replaces the address rather than adding to history.
import { t } from "../../i18n";
import { navigate } from "../../router";
import { kindWord, kindsWord } from "./describe";
import { activityPath, isFiltered, knownKinds, NO_FILTER, PERIODS, type ActivityFilter, type Period } from "./filters";

const PERIOD_WORDS = {
  all: "activity.filter.period.all",
  day: "activity.filter.period.day",
  week: "activity.filter.period.week",
  month: "activity.filter.period.month",
} as const satisfies Record<Period, Parameters<typeof t>[0]>;

export function ActivityFilters({ ws, filter }: { ws: string; filter: ActivityFilter }) {
  const go = (next: ActivityFilter) => navigate(activityPath(ws, next), true);
  const kinds = knownKinds();
  // A kind the catalog has no words for (from a link) is still offered, by its recorded name.
  if (filter.kind && !kinds.includes(filter.kind)) kinds.push(filter.kind);

  return (
    <div role="group" aria-label={t("activity.filters")} className="activity-filters">
      <label className="filter">
        <span>{t("activity.filter.kind")}</span>
        <select
          aria-label={t("activity.filter.kind")}
          value={filter.kind ?? ""}
          onChange={(event) => go({ ...filter, kind: event.target.value || null, entityId: null })}
        >
          <option value="">{t("activity.filter.kind.any")}</option>
          {kinds.map((kind) => (
            <option key={kind} value={kind}>
              {kindsWord(kind)}
            </option>
          ))}
        </select>
      </label>
      <label className="filter">
        <span>{t("activity.filter.period")}</span>
        <select
          aria-label={t("activity.filter.period")}
          value={filter.period}
          onChange={(event) => go({ ...filter, period: event.target.value as Period })}
        >
          {PERIODS.map((period) => (
            <option key={period} value={period}>
              {t(PERIOD_WORDS[period])}
            </option>
          ))}
        </select>
      </label>
      {isFiltered(filter) && (
        <button type="button" onClick={() => go(NO_FILTER)}>
          {t("activity.filter.clear")}
        </button>
      )}
      {filter.kind && filter.entityId && (
        <p className="activity-one">
          {t("activity.filter.one", { kind: kindWord(filter.kind) })}{" "}
          <button type="button" className="link-button" onClick={() => go(NO_FILTER)}>
            {t("activity.filter.one.all")}
          </button>
        </p>
      )}
    </div>
  );
}
