// Core commands. Archiving is orchestrated here, not in the repository: the command applies the
// workspace's rule and then archives (convention C7, ADR 0005).
import { AppError, Nullable, ProjectArgs, ProjectSchema, TaskSchema, Type, Uuid, type ExtensionHost } from "@workdock/shared";

const RenameArgs = Type.Object(
  { projectId: Uuid, name: Type.String({ minLength: 1, maxLength: 120 }) },
  { additionalProperties: false },
);
const CreateTaskArgs = Type.Object(
  { projectId: Uuid, title: Type.String({ minLength: 1, maxLength: 200 }), assigneeId: Type.Optional(Nullable(Uuid)) },
  { additionalProperties: false },
);

export function register(ext: ExtensionHost) {
  ext.command("core.project.rename", { args: RenameArgs, result: ProjectSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    return ctx.data.projects.rename(project.id, args.name.trim());
  });

  ext.command("core.project.archive", { args: ProjectArgs, result: ProjectSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    if (project.status === "archived") throw new AppError("already_archived", 409);
    if (project.openTaskCount > 0 && (await ctx.data.flags.isOn("archive.block_open_tasks"))) {
      throw new AppError("has_open_tasks", 409);
    }
    return ctx.data.projects.archive(project.id);
  });

  ext.command("core.project.restore", { args: ProjectArgs, result: ProjectSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    if (project.status === "active") return project;
    return ctx.data.projects.restore(project.id);
  });

  ext.command("core.task.create", { args: CreateTaskArgs, result: TaskSchema }, async (ctx, args) => {
    const project = await ctx.data.projects.get(args.projectId);
    if (!project) throw new AppError("not_found", 404);
    return ctx.data.tasks.create(project.id, { title: args.title, assigneeId: args.assigneeId ?? null });
  });
}
