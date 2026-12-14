// The templates commands in the palette. The Templates page (/w/<slug>/templates) edits templates
// in full; these cover what is done from a project or from the keyboard.
import { parseTemplateLines, type PaletteApi, type Project, type ProjectTemplate, type RunContext } from "@workdock/shared";

async function pickTemplate(c: RunContext, label = "Template"): Promise<ProjectTemplate | null> {
  const templates = await c.get<ProjectTemplate[]>(`/api/w/${c.ws}/ext/templates/`);
  if (templates.length === 0) {
    c.toast("This workspace has no templates yet");
    return null;
  }
  const index = await c.choose(
    label,
    templates.map((t) => `${t.name} (${t.tasks.length} task${t.tasks.length === 1 ? "" : "s"})`),
  );
  return index === null ? null : templates[index];
}

function tasksWord(n: number): string {
  return `${n} task${n === 1 ? "" : "s"}`;
}

export function activate(palette: PaletteApi) {
  palette.register("templates.apply", {
    async run(c) {
      const template = await pickTemplate(c);
      if (!template) return;
      const name = await c.prompt("Project name");
      if (!name?.trim()) return;
      const query = `name=${encodeURIComponent(name)}&templateId=${template.id}`;
      const { key: suggested } = await c.get<{ key: string }>(`/api/w/${c.ws}/ext/templates/suggested-key?${query}`);
      const key = await c.prompt("Project key", suggested);
      if (!key?.trim()) return;
      const project = (await c.server({ templateId: template.id, name, key: key.trim().toUpperCase() })) as Project;
      c.toast(`Made ${project.name} with ${tasksWord(template.tasks.length)}`);
      c.navigate(`/w/${c.ws}/p/${project.key}`);
    },
  });

  palette.register("templates.add", {
    async run(c) {
      if (!c.project) return;
      const template = await pickTemplate(c, "Add the tasks of");
      if (!template) return;
      await c.server({ templateId: template.id, projectId: c.project.id });
      c.toast(`Added ${tasksWord(template.tasks.length)} from ${template.name}`);
    },
  });

  palette.register("templates.capture", {
    async run(c) {
      if (!c.project) return;
      const name = await c.prompt("Template name", c.project.name);
      if (!name?.trim()) return;
      const template = (await c.server({ projectId: c.project.id, name })) as ProjectTemplate;
      c.toast(`Saved ${template.name} with ${tasksWord(template.tasks.length)}`);
    },
  });

  palette.register("templates.save", {
    async run(c) {
      const name = await c.prompt("Template name");
      if (!name?.trim()) return;
      const lines = await c.prompt("Tasks, separated by ; (#label, @me)");
      if (!lines?.trim()) return;
      const { tasks, problems } = parseTemplateLines(lines.split(";").join("\n"));
      if (problems.length > 0 || tasks.length === 0) {
        c.toast(problems.length ? `Task ${problems[0].line}: ${problems[0].message}` : "A template needs a task");
        return;
      }
      await c.server({ name, tasks });
      c.toast(`Saved ${name} with ${tasksWord(tasks.length)}`);
    },
  });

  palette.register("templates.update", {
    async run(c) {
      const template = await pickTemplate(c, "Rename");
      if (!template) return;
      const name = await c.prompt("New template name", template.name);
      if (!name?.trim() || name.trim() === template.name) return;
      await c.server({ templateId: template.id, name });
      c.toast(`Renamed to ${name.trim()}`);
    },
  });

  palette.register("templates.import", {
    async run(c) {
      const text = await c.prompt("Paste the contents of a template file (.template.json)");
      if (!text?.trim()) return;
      let document: unknown;
      try {
        document = JSON.parse(text);
      } catch {
        c.toast("That is not a template file: it is not JSON");
        return;
      }
      const template = (await c.server({ document })) as ProjectTemplate;
      c.toast(`Imported ${template.name} with ${tasksWord(template.tasks.length)}`);
    },
  });

  palette.register("templates.delete", {
    async run(c) {
      const template = await pickTemplate(c, "Delete");
      if (!template) return;
      const answer = await c.prompt(`Type the template's name to delete it: ${template.name}`);
      if (answer?.trim() !== template.name) return;
      await c.server({ templateId: template.id });
      c.toast(`Deleted ${template.name}`);
    },
  });
}
