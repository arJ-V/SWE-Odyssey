// The form a template is made or changed in: name, description, the key offered for new projects,
// and the tasks in the line form (packages/shared/src/templateText.ts), read as they are typed so
// mistakes show before saving.
import { useState, type FormEvent } from "react";
import { formatTemplateLines, isProjectKey, parseTemplateLines, type ProjectTemplate } from "@workdock/shared";
import { ApiError, http } from "../../api/http";
import { useMutation } from "../../cache/useMutation";
import { toast } from "../Toasts";

const EXAMPLE = "Write the launch post #marketing\nBook the venue @me\nCheck the budget #finance";

function failure(error: unknown): string {
  if (!(error instanceof ApiError)) return String(error);
  const body = error.body as { field?: string; reason?: string } | null;
  if (body?.field === "name" && body.reason === "taken") return "Another template has that name.";
  if (error.code === "invalid") return `Check the ${body?.field ?? "form"}.`;
  return `Could not save the template (${error.code}).`;
}

export function TemplateEditor({
  ws,
  template,
  onDone,
}: {
  ws: string;
  /** The template to change; none for a new one. */
  template: ProjectTemplate | null;
  onDone: (saved: ProjectTemplate | null) => void;
}) {
  const [name, setName] = useState(template?.name ?? "");
  const [description, setDescription] = useState(template?.description ?? "");
  const [suggestedKey, setSuggestedKey] = useState(template?.suggestedKey ?? "");
  const [lines, setLines] = useState(template ? formatTemplateLines(template.tasks) : "");
  const { tasks, problems } = parseTemplateLines(lines);
  const key = suggestedKey.trim().toUpperCase();
  const labelCount = new Set(tasks.flatMap((task) => task.labels)).size;
  const keyProblem = key && !isProjectKey(key) ? "A key is a capital letter, then one to nine capitals or digits." : null;

  const save = useMutation({
    request: () => {
      const fields = { name, description, suggestedKey: key || null, tasks };
      return template
        ? http.post<ProjectTemplate>(`/api/w/${ws}/cmd/templates.update`, { args: { templateId: template.id, ...fields } })
        : http.post<ProjectTemplate>(`/api/w/${ws}/cmd/templates.save`, { args: fields });
    },
    invalidates: ["templates.list"],
  });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || tasks.length === 0 || problems.length > 0 || keyProblem) return;
    try {
      const saved = await save.run(undefined);
      toast(template ? `Saved ${saved.name}` : `Made the template ${saved.name}`);
      onDone(saved);
    } catch (error) {
      toast(failure(error));
    }
  }

  return (
    <form className="template-editor" aria-label={template ? `Edit ${template.name}` : "New template"} onSubmit={submit}>
      <label>
        Template name
        <input value={name} maxLength={80} onChange={(event) => setName(event.target.value)} />
      </label>
      <label>
        Template description
        <input value={description} maxLength={500} onChange={(event) => setDescription(event.target.value)} />
      </label>
      <label>
        Suggested key
        <input
          value={suggestedKey}
          maxLength={10}
          placeholder="Optional, e.g. LAUNCH"
          onChange={(event) => setSuggestedKey(event.target.value.toUpperCase())}
        />
      </label>
      {keyProblem && <p className="error">{keyProblem}</p>}
      <label>
        Template tasks
        <textarea rows={10} value={lines} placeholder={EXAMPLE} onChange={(event) => setLines(event.target.value)} />
      </label>
      <p className="muted">
        One task per line. <code>#name</code> adds a label, <code>@me</code> assigns the task to whoever uses the
        template, and a line starting with <code>//</code> is a note.
      </p>
      {problems.length > 0 && (
        <ul className="error" aria-label="Problems">
          {problems.map((problem) => (
            <li key={`${problem.line}-${problem.message}`}>
              {problem.line ? `Line ${problem.line}: ` : ""}
              {problem.message}
            </li>
          ))}
        </ul>
      )}
      <p className="muted">
        {tasks.length} task{tasks.length === 1 ? "" : "s"}, {labelCount} label{labelCount === 1 ? "" : "s"}
      </p>
      <div className="form-actions">
        <button type="submit" disabled={save.pending || !name.trim() || tasks.length === 0 || problems.length > 0 || Boolean(keyProblem)}>
          Save template
        </button>
        <button type="button" onClick={() => onDone(null)}>
          Cancel
        </button>
      </div>
    </form>
  );
}
