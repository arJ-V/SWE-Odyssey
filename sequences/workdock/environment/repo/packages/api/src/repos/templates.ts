// owns: project_templates, project_template_tasks, directory.users
// Project templates (the templates extension, docs/adr/0011-comments-and-templates.md). Reached only
// through `ctx.data.templates` (extensions/context.ts). A template's tasks are stored by position and
// always replaced together, so a template is never seen half changed.
import type { ProjectTemplate, TemplateSave, TemplateTask, TemplateUpdate } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface TemplateRow {
  id: string;
  name: string;
  description: string;
  suggested_key: string | null;
  tasks: TemplateTask[] | null;
  created_by: string;
  creator_name: string;
  created_at: Date;
  updated_at: Date;
  use_count: number;
  last_used_at: Date | null;
}

const SELECT = `
  SELECT t.id, t.name, t.description, t.suggested_key, t.created_by, u.display_name AS creator_name,
         t.created_at, t.updated_at, t.use_count, t.last_used_at,
         coalesce((SELECT json_agg(json_build_object('title', k.title, 'labels', to_json(k.labels),
                                                     'assignToRunner', k.assign_to_runner) ORDER BY k.position)
                   FROM project_template_tasks k WHERE k.template_id = t.id), '[]'::json) AS tasks
  FROM project_templates t
  JOIN directory.users u ON u.id = t.created_by`;

function toTemplate(row: TemplateRow): ProjectTemplate {
  return {
    type: "project_template",
    id: row.id,
    name: row.name,
    description: row.description,
    suggestedKey: row.suggested_key,
    tasks: row.tasks ?? [],
    createdBy: row.created_by,
    creatorName: row.creator_name,
    createdAt: row.created_at.toISOString(),
    updatedAt: row.updated_at.toISOString(),
    useCount: row.use_count,
    lastUsedAt: row.last_used_at ? row.last_used_at.toISOString() : null,
  };
}

/** The workspace's templates, by name. */
export async function list(ctx: TenantCtx): Promise<ProjectTemplate[]> {
  const rows = await query<TemplateRow>(
    ctx.db,
    `${SELECT} WHERE t.workspace_id = $1 ORDER BY lower(t.name), t.id`,
    [ctx.workspaceId],
  );
  return rows.map(toTemplate);
}

export async function get(ctx: TenantCtx, id: string): Promise<ProjectTemplate | null> {
  const rows = await query<TemplateRow>(ctx.db, `${SELECT} WHERE t.workspace_id = $1 AND t.id = $2`, [ctx.workspaceId, id]);
  return rows[0] ? toTemplate(rows[0]) : null;
}

/** Writes a template's tasks in order, replacing the ones it had. */
async function setTasks(ctx: TenantCtx, templateId: string, tasks: readonly TemplateTask[]): Promise<void> {
  await query(
    ctx.db,
    `DELETE FROM project_template_tasks
     WHERE template_id = (SELECT id FROM project_templates WHERE workspace_id = $1 AND id = $2)`,
    [ctx.workspaceId, templateId],
  );
  if (tasks.length === 0) return;
  // One row per task; a task's labels travel as one JSON array, since a list of lists does not.
  await query(
    ctx.db,
    `INSERT INTO project_template_tasks (template_id, position, title, labels, assign_to_runner)
     SELECT p.id, k.position - 1, k.title,
            ARRAY(SELECT jsonb_array_elements_text(k.labels::jsonb)), k.assign_to_runner
     FROM project_templates p,
          unnest($3::text[], $4::text[], $5::boolean[]) WITH ORDINALITY AS k (title, labels, assign_to_runner, position)
     WHERE p.workspace_id = $1 AND p.id = $2`,
    [
      ctx.workspaceId,
      templateId,
      tasks.map((task) => task.title),
      tasks.map((task) => JSON.stringify(task.labels)),
      tasks.map((task) => task.assignToRunner),
    ],
  );
}

/** A new template made by the context's person. */
export async function save(ctx: TenantCtx, input: TemplateSave): Promise<ProjectTemplate> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `INSERT INTO project_templates (workspace_id, name, description, suggested_key, created_by)
     VALUES ($1, $2, $3, $4, $5)
     RETURNING id`,
    [ctx.workspaceId, input.name, input.description ?? "", input.suggestedKey ?? null, ctx.userId],
  );
  await setTasks(ctx, rows[0].id, input.tasks);
  return (await get(ctx, rows[0].id))!;
}

/** Changes the fields `change` gives; null when there is no such template. */
export async function update(
  ctx: TenantCtx,
  id: string,
  change: Omit<TemplateUpdate, "templateId">,
): Promise<ProjectTemplate | null> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE project_templates SET
        name = coalesce($3, name),
        description = coalesce($4, description),
        suggested_key = CASE WHEN $5 THEN $6 ELSE suggested_key END,
        updated_at = now()
     WHERE workspace_id = $1 AND id = $2
     RETURNING id`,
    [
      ctx.workspaceId,
      id,
      change.name ?? null,
      change.description ?? null,
      "suggestedKey" in change,
      change.suggestedKey ?? null,
    ],
  );
  if (!rows[0]) return null;
  if (change.tasks) await setTasks(ctx, id, change.tasks);
  return get(ctx, id);
}

export async function remove(ctx: TenantCtx, id: string): Promise<boolean> {
  const rows = await query(ctx.db, "DELETE FROM project_templates WHERE workspace_id = $1 AND id = $2 RETURNING id", [
    ctx.workspaceId,
    id,
  ]);
  return rows.length > 0;
}

/** Counts one more use of a template. */
export async function markUsed(ctx: TenantCtx, id: string): Promise<void> {
  await query(
    ctx.db,
    `UPDATE project_templates SET use_count = use_count + 1, last_used_at = now()
     WHERE workspace_id = $1 AND id = $2`,
    [ctx.workspaceId, id],
  );
}
