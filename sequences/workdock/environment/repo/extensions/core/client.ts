import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  palette.register("core.project.rename", {
    async run(c) {
      if (!c.project) return;
      const name = await c.prompt("New project name", c.project.name);
      if (!name) return;
      await c.server({ projectId: c.project.id, name });
      c.toast(`Renamed to ${name}`);
    },
  });

  palette.register("core.project.archive", {
    async run(c) {
      if (!c.project) return;
      await c.server({ projectId: c.project.id });
      c.toast(`Archived ${c.project.name}`);
    },
  });

  palette.register("core.project.restore", {
    async run(c) {
      if (!c.project) return;
      await c.server({ projectId: c.project.id });
      c.toast(`Restored ${c.project.name}`);
    },
  });

  palette.register("core.task.create", {
    async run(c) {
      if (!c.project) return;
      const title = await c.prompt("Task title");
      if (!title) return;
      await c.server({ projectId: c.project.id, title });
      c.toast(`Created ${title}`);
    },
  });

  palette.register("core.go-to-project", {
    async run(c) {
      const key = await c.prompt("Project key");
      if (key) c.navigate(`/w/${c.ws}/p/${key.trim().toUpperCase()}`);
    },
  });
}
