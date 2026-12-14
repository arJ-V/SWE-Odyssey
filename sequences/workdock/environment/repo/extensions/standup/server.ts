// standup.summary: a task in the given project listing what was finished in the last day, by
// person. The task is made by the core command, so it is created exactly as any other task.
import { ProjectArgs, TaskSchema, type ExtensionHost, type Task } from "@workdock/shared";

const DAY_MS = 24 * 60 * 60 * 1000;

export function register(ext: ExtensionHost) {
  ext.command("standup.summary", { args: ProjectArgs, result: TaskSchema }, async (ctx, args) => {
    const done = await ctx.data.tasks.doneSince(new Date(Date.now() - DAY_MS).toISOString());
    const names = new Map((await ctx.data.members.list()).map((m) => [m.userId, m.displayName]));
    const byPerson = new Map<string, number>();
    for (const task of done) {
      const name = task.assigneeId ? (names.get(task.assigneeId) ?? "someone") : "unassigned";
      byPerson.set(name, (byPerson.get(name) ?? 0) + 1);
    }
    const people = [...byPerson].map(([name, count]) => `${name} ${count}`).join(", ");
    const date = new Date().toISOString().slice(0, 10);
    const title = `Standup ${date}: ${done.length} done${people ? ` (${people})` : ""}`.slice(0, 200);
    return (await ext.run("core.task.create", { projectId: args.projectId, title }, ctx)) as Task;
  });
}
