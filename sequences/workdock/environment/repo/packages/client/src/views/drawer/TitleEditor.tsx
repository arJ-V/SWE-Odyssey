// The drawer's title: a heading, and "Rename task" to change it in place (textbox "Task title",
// Enter or "Save title" saves, Escape or "Cancel" leaves it as it was).
import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type FormEvent } from "react";
import type { Task } from "@workdock/shared";
import { t } from "../../i18n";

/** The longest title the API takes (TaskPatchBody in packages/shared/src/schemas/task.ts). */
export const TITLE_MAX = 200;

export interface TitleEditorHandle {
  edit(): void;
}

export const TitleEditor = forwardRef<
  TitleEditorHandle,
  { task: Task; canWrite: boolean; pending: boolean; headingId: string; onSave: (title: string) => Promise<boolean> }
>(function TitleEditor({ task, canWrite, pending, headingId, onSave }, ref) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(task.title);
  const [problem, setProblem] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useImperativeHandle(ref, () => ({
    edit() {
      if (canWrite) setEditing(true);
    },
  }));

  // Another task, or the same task changed elsewhere: show what it is now.
  useEffect(() => {
    if (!editing) setValue(task.title);
  }, [task.title, editing]);
  useEffect(() => {
    setEditing(false);
    setProblem(null);
  }, [task.id]);
  useEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);

  function cancel() {
    setEditing(false);
    setValue(task.title);
    setProblem(null);
    heading.current?.focus();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const title = value.trim();
    if (!title) return setProblem(t("drawer.rename.empty"));
    if (title.length > TITLE_MAX) return setProblem(t("drawer.rename.tooLong", { max: TITLE_MAX }));
    if (title === task.title) return cancel();
    if (await onSave(title)) {
      setEditing(false);
      setProblem(null);
    }
  }

  if (!editing) {
    return (
      <div className="drawer-title">
        <h2 id={headingId} ref={heading} tabIndex={-1} className={task.state === "done" ? "done" : undefined}>
          {task.title}
        </h2>
        {canWrite && (
          <button type="button" onClick={() => setEditing(true)}>
            {t("drawer.rename")}
          </button>
        )}
      </div>
    );
  }
  return (
    <form className="drawer-title editing" onSubmit={submit}>
      <h2 id={headingId} className="visually-hidden">
        {task.title}
      </h2>
      <input
        ref={input}
        aria-label={t("drawer.title")}
        value={value}
        maxLength={TITLE_MAX + 1}
        aria-invalid={problem ? true : undefined}
        onChange={(event) => {
          setValue(event.target.value);
          setProblem(null);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            cancel();
          }
        }}
      />
      <div className="form-actions">
        <button type="submit" disabled={pending}>
          {pending ? t("common.saving") : t("drawer.rename.save")}
        </button>
        <button type="button" onClick={cancel}>
          {t("common.cancel")}
        </button>
      </div>
      {problem && <p className="error">{problem}</p>}
    </form>
  );
});
