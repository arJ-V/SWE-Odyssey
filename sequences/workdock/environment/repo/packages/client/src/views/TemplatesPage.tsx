// The workspace's project templates (the templates extension): what each holds and how often it is
// used, a new project from one, and, with `templates.manage`, making, changing and deleting them.
// Reached from "Templates" in the top bar while the extension is on in the workspace.
import { useState } from "react";
import { can, type Me, type ProjectTemplate } from "@workdock/shared";
import { ApiError, http } from "../api/http";
import { membershipOf } from "../auth/useMe";
import { keys } from "../cache/keys";
import { useMutation } from "../cache/useMutation";
import { useQuery } from "../cache/useQuery";
import { extensionOn } from "../extensions/enabled";
import { TemplateEditor } from "./templates/TemplateEditor";
import { TemplateTasks } from "./templates/TemplateTasks";
import { UseTemplate } from "./templates/UseTemplate";
import { toast } from "./Toasts";

type Open = { kind: "new" } | { kind: "edit"; id: string } | { kind: "use"; id: string } | null;

function used(template: ProjectTemplate): string {
  if (template.useCount === 0) return "never used";
  const last = template.lastUsedAt ? new Date(template.lastUsedAt).toLocaleDateString(undefined, { dateStyle: "medium" }) : "";
  return `used ${template.useCount} time${template.useCount === 1 ? "" : "s"}${last ? `, last on ${last}` : ""}`;
}

export function TemplatesPage({ ws, me }: { ws: string; me: Me }) {
  if (!extensionOn(me, ws, "templates")) {
    return (
      <section className="page">
        <h1>Templates</h1>
        <p className="muted">Templates are switched off in this workspace.</p>
      </section>
    );
  }
  return <Templates ws={ws} me={me} />;
}

function Templates({ ws, me }: { ws: string; me: Me }) {
  const templates = useQuery(keys.templatesList(ws), () => http.get<ProjectTemplate[]>(`/api/w/${ws}/ext/templates/`));
  const role = membershipOf(me, ws)?.role;
  const manage = can(role, "templates.manage");
  const create = can(role, "projects.create");
  const [open, setOpen] = useState<Open>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const importFile = useMutation({
    request: (document: unknown) => http.post<ProjectTemplate>(`/api/w/${ws}/cmd/templates.import`, { args: { document } }),
    invalidates: ["templates.list"],
  });

  async function importTemplate(file: File) {
    let document: unknown;
    try {
      document = JSON.parse(await file.text());
    } catch {
      toast(`${file.name} is not a template file.`);
      return;
    }
    try {
      const template = await importFile.run(document);
      toast(`Imported ${template.name}`);
    } catch (error) {
      toast(`Could not import ${file.name}: ${error instanceof ApiError ? error.code : String(error)}`);
    }
  }

  const remove = useMutation({
    request: (template: ProjectTemplate) =>
      http.post<{ deleted: boolean }>(`/api/w/${ws}/cmd/templates.delete`, { args: { templateId: template.id } }),
    invalidates: ["templates.list"],
  });

  async function deleteTemplate(template: ProjectTemplate) {
    if (!window.confirm(`Delete the template ${template.name}? Projects made from it stay as they are.`)) return;
    try {
      await remove.run(template);
      toast(`Deleted ${template.name}`);
      if (open && open.kind !== "new" && open.id === template.id) setOpen(null);
    } catch (error) {
      toast(`Could not delete ${template.name}: ${error instanceof ApiError ? error.code : String(error)}`);
    }
  }

  function toggle(id: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (templates.status === "error") return <p className="muted">Templates are not available here.</p>;

  const list = (templates.data ?? []).filter(Boolean);
  return (
    <section className="page templates">
      <h1>Templates</h1>
      <p className="muted">
        Start a project from a saved list of tasks, or add one to a project with "Add template tasks to project" in the
        command palette (Ctrl+K).
      </p>
      {manage && open?.kind !== "new" && (
        <p className="form-actions">
          <button type="button" onClick={() => setOpen({ kind: "new" })}>
            New template
          </button>
          <label className="file-button">
            Import a template file
            <input
              type="file"
              accept=".json,application/json"
              disabled={importFile.pending}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void importTemplate(file);
              }}
            />
          </label>
        </p>
      )}
      {open?.kind === "new" && <TemplateEditor ws={ws} template={null} onDone={() => setOpen(null)} />}
      {templates.status === "ready" && list.length === 0 && (
        <p className="muted">
          No templates yet.{manage ? ' Make one here, or open a project and use "Save project as template".' : ""}
        </p>
      )}
      <ul aria-label="Templates" className="template-list">
        {list.map((template) => (
          <li key={template.id}>
            <div className="template-head">
              <span className="title">{template.name}</span>
              <span className="muted">
                {" "}
                · {template.tasks.length} task{template.tasks.length === 1 ? "" : "s"} · {used(template)} · by{" "}
                {template.creatorName}
              </span>
            </div>
            {template.description && <p className="description">{template.description}</p>}
            <div className="template-actions">
              <button type="button" aria-expanded={expanded.has(template.id)} onClick={() => toggle(template.id)}>
                {expanded.has(template.id) ? "Hide" : "Show"} {template.name}
              </button>
              {create && (
                <button type="button" onClick={() => setOpen({ kind: "use", id: template.id })}>
                  Use {template.name}
                </button>
              )}
              <a className="button" href={`/api/w/${ws}/ext/templates/${template.id}/export`} download>
                Export {template.name}
              </a>
              {manage && (
                <>
                  <button type="button" onClick={() => setOpen({ kind: "edit", id: template.id })}>
                    Edit {template.name}
                  </button>
                  <button type="button" disabled={remove.pending} onClick={() => void deleteTemplate(template)}>
                    Delete {template.name}
                  </button>
                </>
              )}
            </div>
            {expanded.has(template.id) && <TemplateTasks template={template} />}
            {open?.kind === "use" && open.id === template.id && (
              <UseTemplate ws={ws} template={template} onDone={() => setOpen(null)} />
            )}
            {open?.kind === "edit" && open.id === template.id && (
              <TemplateEditor ws={ws} template={template} onDone={() => setOpen(null)} />
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
