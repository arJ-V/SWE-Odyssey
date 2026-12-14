// The panel beside the board ("Selection"): how many cards are selected and what can be done to all
// of them at once. Each action changes the tasks one by one through the task API, as a person
// would card by card, so each change is checked and recorded on its own.
import { t } from "../../i18n";

export function SelectionBar({
  count,
  canWrite,
  pending,
  anyOpen,
  anyDone,
  onMove,
  onAssignMe,
  onClear,
}: {
  count: number;
  canWrite: boolean;
  pending: boolean;
  anyOpen: boolean;
  anyDone: boolean;
  onMove: (state: "open" | "done") => void;
  onAssignMe: () => void;
  onClear: () => void;
}) {
  return (
    <aside aria-label={t("board.selection")} className={count > 0 ? "board-selection active" : "board-selection"}>
      <h2>{t("board.selection")}</h2>
      {count === 0 ? (
        <p className="muted">{canWrite ? t("board.selection.hint") : t("board.card.readonly")}</p>
      ) : (
        <>
          <p aria-live="polite">{t("board.selection.count", { count })}</p>
          <div className="selection-actions">
            <button type="button" disabled={!canWrite || pending || !anyOpen} onClick={() => onMove("done")}>
              {t("board.selection.toDone")}
            </button>
            <button type="button" disabled={!canWrite || pending || !anyDone} onClick={() => onMove("open")}>
              {t("board.selection.toOpen")}
            </button>
            <button type="button" disabled={!canWrite || pending} onClick={onAssignMe}>
              {t("board.selection.assignMe")}
            </button>
            <button type="button" disabled={pending} onClick={onClear}>
              {t("board.selection.clear")}
            </button>
          </div>
        </>
      )}
    </aside>
  );
}
