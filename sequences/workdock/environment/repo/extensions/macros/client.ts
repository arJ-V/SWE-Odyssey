import type { Macro, PaletteApi, RunContext } from "@workdock/shared";

async function pickMacro(c: RunContext, own: boolean, userId?: string): Promise<Macro | null> {
  const macros = (await c.get<Macro[]>(`/api/w/${c.ws}/ext/macros/`)).filter((m) => !own || m.userId === userId);
  const index = await c.choose("Macro", macros.map((m) => (m.shared ? `${m.name} (shared)` : m.name)));
  return index === null ? null : macros[index];
}

async function me(c: RunContext): Promise<string> {
  return (await c.get<{ id: string }>("/api/me")).id;
}

export function activate(palette: PaletteApi) {
  palette.register("macros.run", {
    async run(c) {
      const macro = await pickMacro(c, false);
      if (!macro) return;
      await c.server({ macroId: macro.id });
      c.toast(`Ran ${macro.name}`);
    },
  });

  palette.register("macros.save", {
    async run(c) {
      const name = await c.prompt("Macro name");
      if (!name) return;
      const steps = await c.prompt('Steps as JSON, e.g. [{"command": "core.task.create", "args": {...}}]');
      if (!steps) return;
      await c.server({ name, steps: JSON.parse(steps) });
      c.toast(`Saved ${name}`);
    },
  });

  palette.register("macros.share", {
    async run(c) {
      const macro = await pickMacro(c, true, await me(c));
      if (!macro) return;
      await c.server({ macroId: macro.id, shared: !macro.shared });
      c.toast(macro.shared ? `${macro.name} is private again` : `Shared ${macro.name} with the workspace`);
    },
  });

  palette.register("macros.delete", {
    async run(c) {
      const macro = await pickMacro(c, true, await me(c));
      if (!macro) return;
      await c.server({ macroId: macro.id });
      c.toast(`Deleted ${macro.name}`);
    },
  });
}
