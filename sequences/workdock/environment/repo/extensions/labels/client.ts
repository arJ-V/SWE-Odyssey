import type { Label, PaletteApi, RunContext, Task } from "@workdock/shared";

async function pickTask(c: RunContext): Promise<Task | null> {
  if (!c.project) return null;
  const tasks = await c.get<Task[]>(`/api/w/${c.ws}/projects/${c.project.id}/tasks`);
  const index = await c.choose("Task", tasks.map((task) => task.title));
  return index === null ? null : tasks[index];
}

async function pickLabel(c: RunContext, from?: Label[]): Promise<Label | null> {
  const labels = from ?? (await c.get<Label[]>(`/api/w/${c.ws}/ext/labels/`));
  const index = await c.choose("Label", labels.map((label) => label.name));
  return index === null ? null : labels[index];
}

export function activate(palette: PaletteApi) {
  palette.register("labels.create", {
    async run(c) {
      const name = await c.prompt("Label name");
      if (!name) return;
      await c.server({ name });
      c.toast(`Created label ${name}`);
    },
  });

  palette.register("labels.delete", {
    async run(c) {
      const label = await pickLabel(c);
      if (!label) return;
      await c.server({ labelId: label.id });
      c.toast(`Deleted label ${label.name}`);
    },
  });

  palette.register("labels.attach", {
    async run(c) {
      const task = await pickTask(c);
      const label = task && (await pickLabel(c));
      if (!task || !label) return;
      await c.server({ taskId: task.id, labelId: label.id });
      c.toast(`Labelled ${task.title} ${label.name}`);
    },
  });

  palette.register("labels.detach", {
    async run(c) {
      const task = await pickTask(c);
      const label = task && (await pickLabel(c, task.labels));
      if (!task || !label) return;
      await c.server({ taskId: task.id, labelId: label.id });
      c.toast(`Removed ${label.name} from ${task.title}`);
    },
  });

  palette.register("labels.purge", {
    async run(c) {
      const answer = await c.prompt("Type PURGE to delete every label in this workspace");
      if (answer !== "PURGE") return;
      await c.server({});
      c.toast("Purged all labels");
    },
  });
}
