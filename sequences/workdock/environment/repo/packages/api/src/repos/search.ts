// owns: search_documents, search_entries
// The search index (docs/adr/0013-search.md). Documents are written by the indexer
// (packages/api/src/search/documents.ts) in the transaction of the change; searches read
// `search_entries`, the view that decides from the entity tables, as they are now, what may be shown.
import { SNIPPET_CLOSE, SNIPPET_OPEN, type SearchHit, type SearchKind } from "@workdock/shared";
import { query } from "../db/pool.js";
import type { TenantCtx } from "../db/tenant.js";

/** One entity's text, as the index keeps it. */
export interface SearchDocument {
  entity: SearchKind;
  entityId: string;
  /** The extension the entity belongs to; null for core's. */
  extension: string | null;
  projectId: string | null;
  taskId: string | null;
  title: string;
  body: string;
}

/** Writes (or rewrites) an entity's document. */
export async function upsert(ctx: TenantCtx, doc: SearchDocument): Promise<void> {
  await query(
    ctx.db,
    `INSERT INTO search_documents (workspace_id, entity, entity_id, extension, project_id, task_id, title, body)
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
     ON CONFLICT (entity, entity_id) DO UPDATE
       SET extension = EXCLUDED.extension, project_id = EXCLUDED.project_id, task_id = EXCLUDED.task_id,
           title = EXCLUDED.title, body = EXCLUDED.body, updated_at = now()
     WHERE search_documents.workspace_id = EXCLUDED.workspace_id`,
    [ctx.workspaceId, doc.entity, doc.entityId, doc.extension, doc.projectId, doc.taskId, doc.title, doc.body],
  );
}

/** Drops an entity's document (a deleted comment); false when it had none. */
export async function remove(ctx: TenantCtx, entity: SearchKind, entityId: string): Promise<boolean> {
  const rows = await query<{ entity_id: string }>(
    ctx.db,
    "DELETE FROM search_documents WHERE workspace_id = $1 AND entity = $2 AND entity_id = $3 RETURNING entity_id",
    [ctx.workspaceId, entity, entityId],
  );
  return rows.length > 0;
}

/** A search, as the search service (packages/api/src/search/service.ts) planned it. */
export interface SearchPlan {
  words: string[];
  phrases: string[][];
  prefix: string | null;
  excluded: string[];
  kinds: SearchKind[];
  /** The extensions that are on here: other extensions' documents are not shown. */
  extensions: string[];
  includeArchived: boolean;
  projectKey: string | null;
  limit: number;
  offset: number;
}

interface HitRow {
  entity: SearchKind;
  entity_id: string;
  title: string;
  project_id: string | null;
  project_key: string | null;
  project_name: string | null;
  project_status: "active" | "archived" | null;
  task_id: string | null;
  task_title: string | null;
  task_state: "open" | "done" | null;
  rank: number;
  snippet: string;
}

/** The full-text query of a plan, as SQL over its parameters (added to `params`). */
function textQuery(plan: SearchPlan, params: unknown[]): string {
  const parts: string[] = [];
  const param = (value: unknown) => {
    params.push(value);
    return `$${params.length}`;
  };
  if (plan.words.length) parts.push(`plainto_tsquery('simple', ${param(plan.words.join(" "))})`);
  for (const phrase of plan.phrases) parts.push(`phraseto_tsquery('simple', ${param(phrase.join(" "))})`);
  // A prefix is one word of letters and digits (searchQuery.ts), so quoting it is enough.
  if (plan.prefix) parts.push(`to_tsquery('simple', ${param(`'${plan.prefix}':*`)})`);
  for (const word of plan.excluded) parts.push(`!!plainto_tsquery('simple', ${param(word)})`);
  return parts.join(" && ");
}

const HEADLINE = [
  `StartSel=${SNIPPET_OPEN}`,
  `StopSel=${SNIPPET_CLOSE}`,
  "MaxWords=28",
  "MinWords=10",
  "ShortWord=2",
  "MaxFragments=2",
  'FragmentDelimiter=" … "',
].join(", ");

/** A page of hits, best first, and whether there are more. */
export async function find(ctx: TenantCtx, plan: SearchPlan): Promise<{ hits: SearchHit[]; more: boolean }> {
  const params: unknown[] = [ctx.workspaceId];
  const text = textQuery(plan, params);
  if (!text) return { hits: [], more: false };
  params.push(plan.kinds, plan.extensions, plan.includeArchived, plan.projectKey, plan.limit + 1, plan.offset, HEADLINE);
  const n = params.length;
  const [kinds, extensions, archived, key, limit, offset, headline] = [n - 6, n - 5, n - 4, n - 3, n - 2, n - 1, n].map(
    (i) => `$${i}`,
  );
  const rows = await query<HitRow>(
    ctx.db,
    `WITH asked AS (SELECT ${text} AS q),
     ranked AS (
       SELECT e.entity, e.entity_id, e.title, e.body, e.project_id, e.project_key, e.project_name, e.project_status,
              e.task_id, e.task_title, e.task_state, e.updated_at, ts_rank_cd(e.document, asked.q) AS rank, asked.q
       FROM search_entries e, asked
       WHERE e.workspace_id = $1 AND e.document @@ asked.q
         AND e.entity = ANY(${kinds}::text[])
         AND (e.extension IS NULL OR e.extension = ANY(${extensions}::text[]))
         AND (${archived}::boolean OR e.project_status IS NULL OR e.project_status = 'active')
         AND (${key}::text IS NULL OR e.project_key = ${key}::text)
       ORDER BY rank DESC, e.updated_at DESC, e.entity_id
       LIMIT ${limit} OFFSET ${offset}
     )
     SELECT entity, entity_id, title, project_id, project_key, project_name, project_status, task_id, task_title,
            task_state, rank,
            ts_headline('simple', concat_ws(' · ', nullif(title, ''), nullif(body, '')), q, ${headline}) AS snippet
     FROM ranked
     ORDER BY rank DESC, updated_at DESC, entity_id`,
    params,
  );
  const more = rows.length > plan.limit;
  return {
    more,
    hits: rows.slice(0, plan.limit).map((row) => ({
      type: "search_hit",
      id: `${row.entity}:${row.entity_id}`,
      kind: row.entity,
      entityId: row.entity_id,
      title: row.entity === "comment" ? (row.task_title ?? "") : row.title,
      snippet: row.snippet,
      projectId: row.project_id,
      projectKey: row.project_key,
      projectName: row.project_name,
      projectStatus: row.project_status,
      taskId: row.task_id,
      taskState: row.task_state,
      rank: Math.round(Number(row.rank) * 10000) / 10000,
    })),
  };
}

/** Rebuilds the workspace's documents from the entity tables (the database's search_reindex);
 * returns how many it has now. */
export async function reindex(ctx: TenantCtx): Promise<number> {
  const rows = await query<{ count: string }>(ctx.db, "SELECT search_reindex($1) AS count", [ctx.workspaceId]);
  return Number(rows[0]?.count ?? 0);
}

/** How many documents of each kind the workspace has, and how many of them may be shown now. */
export async function counts(ctx: TenantCtx): Promise<{ entity: SearchKind; documents: number; shown: number }[]> {
  const rows = await query<{ entity: SearchKind; documents: number; shown: number }>(
    ctx.db,
    `SELECT d.entity, count(*)::int AS documents,
            count(*) FILTER (WHERE EXISTS (SELECT 1 FROM search_entries e
                                           WHERE e.entity = d.entity AND e.entity_id = d.entity_id))::int AS shown
     FROM search_documents d
     WHERE d.workspace_id = $1
     GROUP BY d.entity
     ORDER BY d.entity`,
    [ctx.workspaceId],
  );
  return rows;
}
