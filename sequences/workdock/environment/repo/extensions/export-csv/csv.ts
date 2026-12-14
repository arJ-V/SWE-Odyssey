// The CSV format: one line per task, labels in the workspace's label order.
import type { CommandCtx, Project, Task } from "@workdock/shared";

const HEADER = ["project", "id", "title", "state", "assignee", "labels"];

function cell(value: string): string {
  return /[",\n\r]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

function line(values: string[]): string {
  return values.map(cell).join(",") + "\r\n";
}

export const header = (): string => line(HEADER);

/** Each label's place in the workspace's label list (the order the labels page shows). */
export async function labelOrder(ctx: CommandCtx, tasks: Task[]): Promise<Map<string, number>> {
  if (!tasks.some((task) => task.labels.length > 0)) return new Map();
  return new Map((await ctx.data.labels.list()).map((label, index) => [label.id, index]));
}

function labelNames(task: Task, order: Map<string, number>): string {
  return [...task.labels]
    .sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0))
    .map((label) => label.name)
    .join(";");
}

export function taskLine(project: Project | undefined, task: Task, order: Map<string, number>): string {
  return line([
    project?.key ?? "",
    task.id,
    task.title,
    task.state,
    task.assigneeId ?? "",
    labelNames(task, order),
  ]);
}
