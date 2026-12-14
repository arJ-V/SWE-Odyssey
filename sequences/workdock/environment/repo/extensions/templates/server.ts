// Templates (README.md): saved lists of tasks a project is started or filled from. The template is
// the workspace's; the project and its tasks are made by the person using it, with their access.
import {
  AppError,
  Deleted,
  ProjectSchema,
  ProjectTemplateSchema,
  suggestProjectKey,
  TemplateAddArgs,
  TemplateApplyArgs,
  TemplateArgs,
  TemplateCaptureArgs,
  TemplateImportArgs,
  TemplateSaveArgs,
  TemplateUpdateArgs,
  type CommandCtx,
  type ExtensionHost,
  type ProjectTemplate,
} from "@workdock/shared";
import { assertNameFree, cleanName, cleanTask, documentOf, fileNameOf, fill, freeName, tasksOf } from "./blueprint.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function template(ctx: CommandCtx, templateId: string): Promise<ProjectTemplate> {
  const found = await ctx.data.templates.get(templateId);
  if (!found) throw new AppError("not_found", 404);
  return found;
}

/** The keys projects of the workspace have, active and archived (a key is never reused). */
async function takenKeys(ctx: CommandCtx): Promise<string[]> {
  const projects = [...(await ctx.data.projects.list("active")), ...(await ctx.data.projects.list("archived"))];
  return projects.map((project) => project.key);
}

export function register(ext: ExtensionHost) {
  ext.command("templates.save", { args: TemplateSaveArgs, result: ProjectTemplateSchema }, async (ctx, args) => {
    const name = cleanName(args.name);
    await assertNameFree(ctx, name);
    return ctx.data.templates.save({
      name,
      description: (args.description ?? "").trim(),
      suggestedKey: args.suggestedKey ?? null,
      tasks: args.tasks.map(cleanTask),
    });
  });

  ext.command("templates.update", { args: TemplateUpdateArgs, result: ProjectTemplateSchema }, async (ctx, args) => {
    const current = await template(ctx, args.templateId);
    const { templateId: _id, ...change } = args;
    if (change.name !== undefined) {
      change.name = cleanName(change.name);
      await assertNameFree(ctx, change.name, current.id);
    }
    if (change.description !== undefined) change.description = change.description.trim();
    if (change.tasks) change.tasks = change.tasks.map(cleanTask);
    const updated = await ctx.data.templates.update(current.id, change);
    if (!updated) throw new AppError("not_found", 404);
    return updated;
  });

  ext.command("templates.capture", { args: TemplateCaptureArgs, result: ProjectTemplateSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    const tasks = tasksOf(await ctx.data.tasks.list(project.id), args.includeDone ?? false);
    if (tasks.length === 0) throw new AppError("invalid", 400, { field: "projectId", reason: "no_tasks" });
    const name = cleanName(args.name);
    await assertNameFree(ctx, name);
    return ctx.data.templates.save({ name, description: `Made from ${project.name} (${project.key}).`, suggestedKey: null, tasks });
  });

  ext.command("templates.import", { args: TemplateImportArgs, result: ProjectTemplateSchema }, async (ctx, args) => {
    const { document } = args;
    return ctx.data.templates.save({
      name: await freeName(ctx, cleanName(document.name)),
      description: document.description.trim(),
      suggestedKey: document.suggestedKey,
      tasks: document.tasks.map(cleanTask),
    });
  });

  ext.command("templates.delete", { args: TemplateArgs, result: Deleted }, async (ctx, args) => {
    const found = await template(ctx, args.templateId);
    return { deleted: await ctx.data.templates.remove(found.id) };
  });

  ext.command("templates.apply", { args: TemplateApplyArgs, result: ProjectSchema }, async (ctx, args) => {
    const used = await template(ctx, args.templateId);
    const name = args.name.replace(/\s+/g, " ").trim();
    if (!name) throw new AppError("invalid", 400, { field: "name" });
    const taken = await takenKeys(ctx);
    if (taken.includes(args.key)) {
      const suggestion = suggestProjectKey(name, taken, used.suggestedKey);
      throw new AppError("invalid", 400, { field: "key", reason: "taken", suggestion });
    }
    const project = await ctx.data.templates.createProject(args.key, name);
    await fill(ext, ctx, used, project.id);
    await ctx.data.templates.markUsed(used.id);
    return (await ctx.data.projects.get(project.id))!;
  });

  ext.command("templates.add", { args: TemplateAddArgs, result: ProjectSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    if (project.status === "archived") throw new AppError("already_archived", 409);
    const used = await template(ctx, args.templateId);
    await fill(ext, ctx, used, project.id);
    await ctx.data.templates.markUsed(used.id);
    return (await ctx.data.projects.get(project.id))!;
  });

  ext.route("GET", "/api/w/:ws/ext/templates/", async (ctx) => ctx.data.templates.list());

  // The key a new project from a template would get: ?name=<project name>[&templateId=<id>].
  ext.route("GET", "/api/w/:ws/ext/templates/suggested-key", async (ctx, request) => {
    const { name, templateId } = (request.query ?? {}) as { name?: unknown; templateId?: unknown };
    if (typeof name !== "string" || !name.trim()) throw new AppError("invalid", 400, { field: "name" });
    const preferred =
      typeof templateId === "string" && UUID.test(templateId) ? (await ctx.data.templates.get(templateId))?.suggestedKey : null;
    return { key: suggestProjectKey(name, await takenKeys(ctx), preferred) };
  });

  // A template as a file to download (templates.import reads it back, in this workspace or another).
  ext.route("GET", "/api/w/:ws/ext/templates/:templateId/export", async (ctx, request, reply) => {
    const { templateId } = request.params as { templateId?: string };
    if (!templateId || !UUID.test(templateId)) throw new AppError("not_found", 404);
    const found = await template(ctx, templateId);
    reply.header("content-disposition", `attachment; filename="${fileNameOf(found)}"`);
    return documentOf(found);
  });

  ext.route("GET", "/api/w/:ws/ext/templates/:templateId", async (ctx, request) => {
    const { templateId } = request.params as { templateId?: string };
    if (!templateId || !UUID.test(templateId)) throw new AppError("not_found", 404);
    return template(ctx, templateId);
  });
}
