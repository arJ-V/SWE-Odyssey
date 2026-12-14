// What a template holds and how it is used. A template is a list of tasks with label names; using
// it makes each task with core.task.create and labels it with labels.attach, run as steps of the
// templates command (ext.run), so the tasks and labels are made exactly as the palette makes them:
// the same checks, the same activity events (`via` the templates command), in one transaction.
import {
  AppError,
  type CommandCtx,
  type ExtensionHost,
  type Label,
  type ProjectTemplate,
  type Task,
  type TemplateDocument,
  type TemplateTask,
} from "@workdock/shared";

const MAX_TASKS = 100;
const MAX_LABELS = 10;

/** A task as it is stored: the title's white space collapsed, label names trimmed, lower case and
 * each once (labels.create stores names that way, and finds them by them). */
export function cleanTask(task: TemplateTask): TemplateTask {
  const title = task.title.replace(/\s+/g, " ").trim();
  if (!title) throw new AppError("invalid", 400, { field: "tasks", reason: "empty_title" });
  const labels: string[] = [];
  for (const raw of task.labels) {
    const name = raw.trim().toLowerCase();
    if (!name) throw new AppError("invalid", 400, { field: "tasks", reason: "empty_label" });
    if (!labels.includes(name)) labels.push(name);
  }
  return { title, labels: labels.slice(0, MAX_LABELS), assignToRunner: task.assignToRunner };
}

export function cleanName(name: string): string {
  const clean = name.replace(/\s+/g, " ").trim();
  if (!clean) throw new AppError("invalid", 400, { field: "name" });
  return clean;
}

/** Refuses a template name another template of the workspace has (names are compared without case). */
export async function assertNameFree(ctx: CommandCtx, name: string, except?: string): Promise<void> {
  const lower = name.toLowerCase();
  const clash = (await ctx.data.templates.list()).find((t) => t.id !== except && t.name.toLowerCase() === lower);
  if (clash) throw new AppError("invalid", 400, { field: "name", reason: "taken" });
}

/** `name`, or the first of "name (imported)", "name (imported 2)", ... no template of the workspace has. */
export async function freeName(ctx: CommandCtx, name: string): Promise<string> {
  const taken = new Set((await ctx.data.templates.list()).map((t) => t.name.toLowerCase()));
  if (!taken.has(name.toLowerCase())) return name;
  for (let n = 1; n < 100; n++) {
    const suffix = n === 1 ? " (imported)" : ` (imported ${n})`;
    const candidate = `${name.slice(0, 80 - suffix.length)}${suffix}`;
    if (!taken.has(candidate.toLowerCase())) return candidate;
  }
  throw new AppError("invalid", 400, { field: "name", reason: "taken" });
}

/** A template as a file (TemplateDocumentSchema): its content, without ids, people or counts. */
export function documentOf(template: ProjectTemplate): TemplateDocument {
  return {
    format: "workdock.project-template",
    version: 1,
    name: template.name,
    description: template.description,
    suggestedKey: template.suggestedKey,
    tasks: template.tasks,
  };
}

/** A file name for a template's file: its name in lower case, words joined by dashes. */
export function fileNameOf(template: ProjectTemplate): string {
  const stem = template.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  return `${stem || "template"}.template.json`;
}

/** The tasks of a project as a template's: open ones (or all), titles and label names, unassigned. */
export function tasksOf(tasks: readonly Task[], includeDone: boolean): TemplateTask[] {
  return tasks
    .filter((task) => includeDone || task.state === "open")
    .slice(0, MAX_TASKS)
    .map((task) =>
      cleanTask({ title: task.title, labels: task.labels.map((label) => label.name), assignToRunner: false }),
    );
}

/**
 * Makes a template's tasks in a project, in order, as steps of the running command. A task's label
 * is the workspace's label of that name, made with labels.create when there is none. Labels are
 * extras: a label step that is refused (the labels extension switched off, say) leaves the task
 * without that label instead of failing the whole template, so it runs with `ext.attempt`. The
 * tasks themselves are not extras: a task that cannot be made fails the command, and nothing the
 * template made is kept.
 */
export async function fill(ext: ExtensionHost, ctx: CommandCtx, template: ProjectTemplate, projectId: string): Promise<void> {
  const labels = new Map<string, string | null>();
  let loaded = false;

  async function labelId(name: string): Promise<string | null> {
    if (!loaded) {
      for (const label of await ctx.data.labels.list()) labels.set(label.name, label.id);
      loaded = true;
    }
    if (labels.has(name)) return labels.get(name) ?? null;
    const made = await ext.attempt("labels.create", { name }, ctx);
    const id = made.ok ? (made.result as Pick<Label, "id">).id : null;
    labels.set(name, id);
    return id;
  }

  for (const item of template.tasks) {
    const task = (await ext.run(
      "core.task.create",
      { projectId, title: item.title, assigneeId: item.assignToRunner ? ctx.member.userId : null },
      ctx,
    )) as Task;
    for (const name of item.labels) {
      const id = await labelId(name);
      if (id) await ext.attempt("labels.attach", { taskId: task.id, labelId: id }, ctx);
    }
  }
}
