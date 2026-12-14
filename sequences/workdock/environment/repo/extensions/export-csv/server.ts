// The CSV routes are served on the raw scoped instance (ext.fastify) so they can stream.
import { AppError, type ExtensionHost } from "@workdock/shared";
import { header, labelOrder, taskLine } from "./csv.js";

/** A body that sends rows as they are produced: large workspaces are not built in memory. */
function stream(rows: () => AsyncGenerator<string>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const iterator = rows();
  return new ReadableStream({
    async pull(controller) {
      const next = await iterator.next();
      if (next.done) controller.close();
      else controller.enqueue(encoder.encode(next.value));
    },
  });
}

export function register(ext: ExtensionHost) {
  ext.fastify.get(
    "/api/w/:ws/ext/export-csv/projects/:projectId.csv",
    { config: { permission: "tasks.export" } },
    async (request, reply) => {
      const ctx = await ext.contextFor(request);
      const { projectId } = request.params as { projectId: string };
      const project = await ctx.data.projects.get(projectId);
      if (!project) throw new AppError("not_found", 404);
      const tasks = await ctx.data.tasks.list(project.id);
      const order = await labelOrder(ctx, tasks);
      reply
        .header("content-type", "text/csv; charset=utf-8")
        .header("content-disposition", `attachment; filename="${project.key}.csv"`);
      return reply.send(
        stream(async function* () {
          yield header();
          for (const task of tasks) yield taskLine(project, task, order);
        }),
      );
    },
  );

  ext.fastify.get(
    "/api/w/:ws/ext/export-csv/workspace.csv",
    { config: { permission: "workspace.export" } },
    async (request, reply) => {
      const ctx = await ext.contextFor(request);
      const projects = new Map(
        [...(await ctx.data.projects.list("active")), ...(await ctx.data.projects.list("archived"))].map((p) => [p.id, p]),
      );
      const tasks = await ctx.data.tasks.listAll();
      const order = await labelOrder(ctx, tasks);
      reply
        .header("content-type", "text/csv; charset=utf-8")
        .header("content-disposition", `attachment; filename="${ctx.workspace.slug}.csv"`);
      return reply.send(
        stream(async function* () {
          yield header();
          for (const task of tasks) yield taskLine(projects.get(task.projectId), task, order);
        }),
      );
    },
  );
}
