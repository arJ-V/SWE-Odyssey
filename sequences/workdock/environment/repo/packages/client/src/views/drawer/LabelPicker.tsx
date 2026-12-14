// The drawer's labels: a group "Labels" with a checkbox per label of the workspace, ticked for the
// task's labels; ticking runs the labels extension's `labels.attach`, unticking `labels.detach`.
//
// Whether the person may change labels here is the palette's answer, not a rule of its own: the
// boxes are offered when the palette offers "Add label to task" and "Remove label from task" in
// this workspace (palette/registry.ts availableCommands: the command's extension is on and the
// person's role holds its permission, by the `me` passed in). Otherwise the labels are shown as
// they are. The component is rendered only while the labels extension is on.
import type { Label, Me, Task } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";
import { t } from "../../i18n";
import { availableCommands } from "../../palette/registry";
import { ErrorState, Loading } from "../states/States";

export function labelCommandsOffered(ws: string, me: Me): { attach: boolean; detach: boolean } {
  const ids = new Set(availableCommands(ws, me).map((command) => command.id));
  return { attach: ids.has("labels.attach"), detach: ids.has("labels.detach") };
}

export function LabelPicker({
  ws,
  me,
  task,
  canWrite,
  pending,
  onToggle,
}: {
  ws: string;
  me: Me;
  task: Task;
  canWrite: boolean;
  pending: boolean;
  onToggle: (label: Label, on: boolean) => void;
}) {
  const labels = useQuery(keys.labelsList(ws), () => http.get<Label[]>(`/api/w/${ws}/ext/labels/`));
  const offered = labelCommandsOffered(ws, me);
  const own = new Set((task.labels ?? []).map((label) => label.id));
  const all = (labels.data ?? []).filter(Boolean);

  if (!canWrite || (!offered.attach && !offered.detach)) {
    return (task.labels ?? []).length === 0 ? (
      <span className="muted">{t("drawer.labels.none")}</span>
    ) : (
      <span className="drawer-labels">
        {(task.labels ?? []).map((label) => (
          <span key={label.id} className="label" style={{ borderColor: label.color }}>
            {label.name}
          </span>
        ))}
      </span>
    );
  }
  if (labels.status === "error") return <ErrorState error={labels.error} ws={ws} families={["labels.list"]} />;
  if (labels.status === "loading") return <Loading />;
  if (all.length === 0) return <span className="muted">{t("drawer.labels.noneInWorkspace")}</span>;

  return (
    <div role="group" aria-label={t("drawer.labels")} className="label-picker">
      {all.map((label) => {
        const on = own.has(label.id);
        const allowed = on ? offered.detach : offered.attach;
        return (
          <label key={label.id} className="label-option" style={{ borderColor: label.color }}>
            <input
              type="checkbox"
              checked={on}
              disabled={pending || !allowed}
              onChange={(event) => onToggle(label, event.target.checked)}
            />
            {label.name}
          </label>
        );
      })}
    </div>
  );
}
