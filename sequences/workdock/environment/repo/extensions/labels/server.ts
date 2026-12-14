import { AppError, Deleted, LabelSchema, TaskSchema, Type, Uuid, type ExtensionHost } from "@workdock/shared";

const COLOR = Type.String({ pattern: "^#[0-9a-fA-F]{6}$" });
const CreateArgs = Type.Object(
  { name: Type.String({ minLength: 1, maxLength: 40 }), color: Type.Optional(COLOR) },
  { additionalProperties: false },
);
const CreatedLabel = Type.Object({ id: Uuid, name: Type.String(), color: Type.String() });
const LabelArgs = Type.Object({ labelId: Uuid }, { additionalProperties: false });
const TaskLabelArgs = Type.Object({ taskId: Uuid, labelId: Uuid }, { additionalProperties: false });
const Purged = Type.Object({ purged: Type.Integer() });

export function register(ext: ExtensionHost) {
  ext.command("labels.create", { args: CreateArgs, result: CreatedLabel }, async (ctx, args) => {
    const name = args.name.trim().toLowerCase();
    if ((await ctx.data.labels.list()).some((label) => label.name === name)) throw new AppError("invalid", 400);
    return ctx.data.labels.create(name, args.color);
  });

  ext.command("labels.delete", { args: LabelArgs, result: Deleted }, async (ctx, args) => {
    return { deleted: await ctx.data.labels.delete(args.labelId) };
  });

  ext.command("labels.attach", { args: TaskLabelArgs, result: TaskSchema }, async (ctx, args) => {
    const task = await ctx.data.tasks.get(args.taskId);
    const label = await ctx.data.labels.get(args.labelId);
    if (!task || !label) throw new AppError("not_found", 404);
    await ctx.data.labels.attach(task.id, label.id);
    return (await ctx.data.tasks.get(task.id))!;
  });

  ext.command("labels.detach", { args: TaskLabelArgs, result: TaskSchema }, async (ctx, args) => {
    const task = await ctx.data.tasks.get(args.taskId);
    if (!task) throw new AppError("not_found", 404);
    await ctx.data.labels.detach(task.id, args.labelId);
    return (await ctx.data.tasks.get(task.id))!;
  });

  ext.command("labels.purge", { args: Type.Object({}, { additionalProperties: false }), result: Purged }, async (ctx) => {
    return { purged: await ctx.data.labels.purge() };
  });

  ext.route("GET", "/api/w/:ws/ext/labels/", async (ctx) => ctx.data.labels.list());
}
