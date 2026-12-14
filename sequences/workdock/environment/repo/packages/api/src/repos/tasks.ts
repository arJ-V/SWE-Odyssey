// owns: tasks, task_details
import type { Label, Task, TaskCreate, TaskPatch } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

interface TaskRow {
  id: string;
  project_id: string;
  title: string;
  state: "open" | "done";
  assignee_id: string | null;
  labels: Omit<Label, "type">[];
}

const COLUMNS = "id, project_id, title, state, assignee_id, labels";

function toTask(row: TaskRow): Task {
  return {
    type: "task",
    id: row.id,
    projectId: row.project_id,
    title: row.title,
    state: row.state,
    assigneeId: row.assignee_id,
    labels: (row.labels ?? []).map((label) => ({ type: "label", ...label })),
  };
}

export async function list(ctx: TenantCtx, projectId: string): Promise<Task[]> {
  const rows = await query<TaskRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM task_details WHERE workspace_id = $1 AND project_id = $2 ORDER BY created_at, id`,
    [ctx.workspaceId, projectId],
  );
  return rows.map(toTask);
}

export async function listAll(ctx: TenantCtx): Promise<Task[]> {
  const rows = await query<TaskRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM task_details WHERE workspace_id = $1 ORDER BY project_id, created_at, id`,
    [ctx.workspaceId],
  );
  return rows.map(toTask);
}

/** A person's tasks in the workspace's active projects ("My tasks", "Assigned to me"). */
export async function assignedTo(ctx: TenantCtx, userId: string): Promise<Task[]> {
  const rows = await query<TaskRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM task_details
     WHERE workspace_id = $1 AND assignee_id = $2 AND project_status = 'active' ORDER BY created_at, id`,
    [ctx.workspaceId, userId],
  );
  return rows.map(toTask);
}

export async function get(ctx: TenantCtx, id: string): Promise<Task | null> {
  const rows = await query<TaskRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM task_details WHERE workspace_id = $1 AND id = $2`,
    [ctx.workspaceId, id],
  );
  return rows[0] ? toTask(rows[0]) : null;
}

/** A new open task. `created_at` is the moment of the insert, not of the transaction, so tasks one
 * command makes (a template's, a macro's steps) are listed in the order it made them. */
export async function create(ctx: TenantCtx, projectId: string, input: TaskCreate): Promise<Task> {
  const rows = await query<Omit<TaskRow, "labels">>(
    ctx.db,
    `INSERT INTO tasks (workspace_id, project_id, title, assignee_id, created_at)
     VALUES ($1, $2, $3, $4, clock_timestamp())
     RETURNING id, project_id, title, state, assignee_id`,
    [ctx.workspaceId, projectId, input.title, input.assigneeId ?? null],
  );
  return toTask({ ...rows[0], labels: [] });
}

export async function update(ctx: TenantCtx, id: string, patch: TaskPatch): Promise<Task | null> {
  const rows = await query<{ id: string }>(
    ctx.db,
    `UPDATE tasks SET
        title = coalesce($3, title),
        state = coalesce($4, state),
        assignee_id = CASE WHEN $5 THEN $6::uuid ELSE assignee_id END,
        completed_at = CASE WHEN $4 = 'done' AND state <> 'done' THEN now()
                            WHEN $4 = 'open' THEN NULL ELSE completed_at END,
        updated_at = now()
     WHERE workspace_id = $1 AND id = $2
     RETURNING id`,
    [ctx.workspaceId, id, patch.title ?? null, patch.state ?? null, "assigneeId" in patch, patch.assigneeId ?? null],
  );
  return rows[0] ? get(ctx, id) : null;
}

export async function doneSince(ctx: TenantCtx, since: string): Promise<Task[]> {
  const rows = await query<TaskRow>(
    ctx.db,
    `SELECT ${COLUMNS} FROM task_details WHERE workspace_id = $1 AND state = 'done' AND completed_at >= $2
     ORDER BY completed_at, id`,
    [ctx.workspaceId, since],
  );
  return rows.map(toTask);
}
