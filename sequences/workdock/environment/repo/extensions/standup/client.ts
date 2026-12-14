import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  palette.register("standup.summary", {
    async run(c) {
      if (!c.project) return;
      await c.server({ projectId: c.project.id });
      c.toast("Posted the standup summary");
    },
  });
}
