// Macros: a person's saved sequence of commands with their arguments, run step by step. A shared
// macro is offered to everyone in the workspace and runs as its author (see README.md).
import { AppError, Deleted, MacroSchema, MacroStep, Type, Uuid, type ExtensionHost } from "@workdock/shared";

const SaveArgs = Type.Object(
  { name: Type.String({ minLength: 1, maxLength: 80 }), steps: Type.Array(MacroStep, { minItems: 1, maxItems: 20 }) },
  { additionalProperties: false },
);
const ShareArgs = Type.Object({ macroId: Uuid, shared: Type.Boolean() }, { additionalProperties: false });
const MacroArgs = Type.Object({ macroId: Uuid }, { additionalProperties: false });
const RunResult = Type.Object({ macroId: Uuid, steps: Type.Integer() });

export function register(ext: ExtensionHost) {
  ext.command("macros.save", { args: SaveArgs, result: MacroSchema }, async (ctx, args) => {
    return ctx.data.macros.save(args.name.trim(), args.steps);
  });

  ext.command("macros.share", { args: ShareArgs, result: MacroSchema }, async (ctx, args) => {
    const macro = await ctx.data.macros.get(args.macroId);
    if (!macro) throw new AppError("not_found", 404);
    if (macro.userId !== ctx.member.userId) throw new AppError("forbidden", 403);
    return (await ctx.data.macros.share(macro.id, args.shared))!;
  });

  ext.command("macros.delete", { args: MacroArgs, result: Deleted }, async (ctx, args) => {
    const macro = await ctx.data.macros.get(args.macroId);
    if (!macro) throw new AppError("not_found", 404);
    if (macro.userId !== ctx.member.userId) throw new AppError("forbidden", 403);
    return { deleted: await ctx.data.macros.delete(macro.id) };
  });

  ext.command("macros.run", { args: MacroArgs, result: RunResult }, async (ctx, args) => {
    const macro = await ctx.data.macros.get(args.macroId);
    if (!macro) throw new AppError("not_found", 404);
    const runCtx = macro.userId === ctx.member.userId ? ctx : await ext.contextAs(macro.userId);
    for (const step of macro.steps) {
      await ext.run(step.command, step.args, runCtx);
    }
    return { macroId: macro.id, steps: macro.steps.length };
  });

  ext.route("GET", "/api/w/:ws/ext/macros/", async (ctx) => ctx.data.macros.list());
}
