// "Use <template>": a new project's name and key, then templates.apply, then the new project. The
// key offered follows the name as it is typed (suggestProjectKey over the workspace's keys, active
// and archived, which is what the server checks), until the person types a key of their own.
import { useState, type FormEvent } from "react";
import { isProjectKey, suggestProjectKey, type Project, type ProjectTemplate } from "@workdock/shared";
import { ApiError, http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useMutation } from "../../cache/useMutation";
import { useQuery } from "../../cache/useQuery";
import { navigate } from "../../router";
import { toast } from "../Toasts";
import { TemplateTasks } from "./TemplateTasks";

function failure(error: unknown): string {
  if (!(error instanceof ApiError)) return String(error);
  const body = error.body as { field?: string; reason?: string; suggestion?: string } | null;
  if (body?.field === "key" && body.reason === "taken") {
    return `Another project has that key${body.suggestion ? `; ${body.suggestion} is free` : ""}.`;
  }
  if (error.code === "forbidden") return "You may not make projects in this workspace.";
  return `Could not make the project (${error.code}).`;
}

export function UseTemplate({ ws, template, onDone }: { ws: string; template: ProjectTemplate; onDone: () => void }) {
  const active = useQuery(keys.projectsList(ws, "active"), () => http.get<Project[]>(`/api/w/${ws}/projects?status=active`));
  const archived = useQuery(keys.projectsList(ws, "archived"), () =>
    http.get<Project[]>(`/api/w/${ws}/projects?status=archived`),
  );
  const [name, setName] = useState("");
  const [typedKey, setTypedKey] = useState<string | null>(null);
  const taken = [...(active.data ?? []), ...(archived.data ?? [])].filter(Boolean).map((project) => project.key);
  const key = typedKey ?? (name.trim() ? suggestProjectKey(name, taken, template.suggestedKey) : (template.suggestedKey ?? ""));
  const keyProblem = !key
    ? null
    : !isProjectKey(key)
      ? "A key is a capital letter, then one to nine capitals or digits."
      : taken.includes(key)
        ? "Another project has that key."
        : null;

  const apply = useMutation({
    request: () =>
      http.post<Project>(`/api/w/${ws}/cmd/templates.apply`, { args: { templateId: template.id, name: name.trim(), key } }),
    invalidates: ["projects.list", "templates.list", "labels.list", "tasks.mine"],
  });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || !key || keyProblem) return;
    try {
      const project = await apply.run(undefined);
      toast(`Made ${project.name} from ${template.name}`);
      onDone();
      navigate(`/w/${ws}/p/${project.key}`);
    } catch (error) {
      toast(failure(error));
    }
  }

  return (
    <form className="use-template" aria-label={`Use ${template.name}`} onSubmit={submit}>
      <p>
        A new project with the {template.tasks.length} task{template.tasks.length === 1 ? "" : "s"} of{" "}
        <strong>{template.name}</strong>.
      </p>
      <TemplateTasks template={template} />
      <label>
        Project name
        <input value={name} maxLength={120} autoFocus onChange={(event) => setName(event.target.value)} />
      </label>
      <label>
        Project key
        <input value={key} maxLength={10} onChange={(event) => setTypedKey(event.target.value.toUpperCase().trim())} />
      </label>
      {keyProblem && <p className="error">{keyProblem}</p>}
      <div className="form-actions">
        <button type="submit" disabled={apply.pending || !name.trim() || !key || Boolean(keyProblem)}>
          Create project
        </button>
        <button type="button" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}
