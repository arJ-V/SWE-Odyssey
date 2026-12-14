// The board's filter bar: whose cards ("Filter by assignee"), which label ("Filter by label", while
// the labels extension is on) and words of the title ("Filter by title"). Filters change only what
// the board shows (./filters).
import type { Label, Me } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { extensionOn } from "../../extensions/enabled";
import { t } from "../../i18n";
import type { Person } from "../tasks/meta";
import { assigneeFrom, assigneeValue, isActive, NO_FILTER, type BoardFilter } from "./filters";

/** The workspace's labels; rendered only while the labels extension is on, so nothing is fetched
 * from a switched-off extension. */
function LabelFilter({ ws, value, onChange }: { ws: string; value: string | null; onChange: (labelId: string | null) => void }) {
  const labels = useQuery(keys.labelsList(ws), () => http.get<Label[]>(`/api/w/${ws}/ext/labels/`));
  const list = (labels.data ?? []).filter(Boolean);
  if (labels.status !== "ready" || list.length === 0) return null;
  return (
    <label className="filter">
      <span>{t("board.filter.label")}</span>
      <select aria-label={t("board.filter.label")} value={value ?? ""} onChange={(event) => onChange(event.target.value || null)}>
        <option value="">{t("board.filter.label.any")}</option>
        {list.map((label) => (
          <option key={label.id} value={label.id}>
            {label.name}
          </option>
        ))}
      </select>
    </label>
  );
}

export function BoardFilters({
  ws,
  me,
  people,
  filter,
  onChange,
}: {
  ws: string;
  me: Me | undefined;
  people: readonly Person[];
  filter: BoardFilter;
  onChange: (next: BoardFilter) => void;
}) {
  return (
    <div role="group" aria-label={t("board.filters")} className="board-filters">
      <label className="filter">
        <span>{t("board.filter.assignee")}</span>
        <select
          aria-label={t("board.filter.assignee")}
          value={assigneeValue(filter.assignee)}
          onChange={(event) => onChange({ ...filter, assignee: assigneeFrom(event.target.value) })}
        >
          <option value="anyone">{t("board.filter.assignee.anyone")}</option>
          <option value="me">{t("board.filter.assignee.me")}</option>
          <option value="nobody">{t("board.filter.assignee.nobody")}</option>
          {people
            .filter((person) => person.userId !== me?.id)
            .map((person) => (
              <option key={person.userId} value={`person:${person.userId}`}>
                {person.name}
              </option>
            ))}
        </select>
      </label>
      {extensionOn(me, ws, "labels") && (
        <LabelFilter ws={ws} value={filter.labelId} onChange={(labelId) => onChange({ ...filter, labelId })} />
      )}
      <label className="filter grow">
        <span className="visually-hidden">{t("board.filter.text")}</span>
        <input
          type="search"
          aria-label={t("board.filter.text")}
          placeholder={t("board.filter.text.placeholder")}
          value={filter.text}
          maxLength={200}
          onChange={(event) => onChange({ ...filter, text: event.target.value })}
          onKeyDown={(event) => {
            if (event.key === "Escape" && filter.text) {
              event.preventDefault();
              onChange({ ...filter, text: "" });
            }
          }}
        />
      </label>
      {isActive(filter) && (
        <button type="button" onClick={() => onChange(NO_FILTER)}>
          {t("board.filter.clear")}
        </button>
      )}
    </div>
  );
}
