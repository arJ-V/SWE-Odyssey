// Keeping the search index (docs/adr/0013-search.md): every recorded change offers the entity it
// wrote (the activity event's `after`, or `before` when the change answered with something else),
// and the entity's document is written again from it in the same transaction. A change that is
// rolled back leaves the index as it was.
//
// Only text and ids go in. Whether a document is shown (its project archived, the comment deleted,
// the template gone, the extension switched off) is read when someone searches, so nothing here has
// to follow archives, restores or switches.
import {
  SEARCH_KIND_EXTENSION,
  type ActivityRecord,
  type Comment,
  type Project,
  type ProjectTemplate,
  type SearchKind,
  type Task,
} from "@workdock/shared";
import type { TenantCtx } from "../db/tenant.js";
import * as index from "../repos/search.js";
import type { SearchDocument } from "../repos/search.js";

type Indexable = Project | Task | Comment | ProjectTemplate;

const KIND_OF: Record<Indexable["type"], SearchKind> = {
  project: "project",
  task: "task",
  comment: "comment",
  project_template: "project_template",
};

function isIndexable(value: unknown): value is Indexable {
  if (typeof value !== "object" || value === null) return false;
  const { type, id } = value as { type?: unknown; id?: unknown };
  return typeof type === "string" && typeof id === "string" && Object.prototype.hasOwnProperty.call(KIND_OF, type);
}

/** An entity's document; null when the entity should not be found at all (a deleted comment). */
export function documentOf(entity: Indexable): SearchDocument | null {
  const kind = KIND_OF[entity.type];
  const extension = SEARCH_KIND_EXTENSION[kind] ?? null;
  switch (entity.type) {
    case "project":
      return { entity: kind, entityId: entity.id, extension, projectId: entity.id, taskId: null, title: entity.name, body: entity.key };
    case "task":
      return {
        entity: kind,
        entityId: entity.id,
        extension,
        projectId: entity.projectId,
        taskId: entity.id,
        title: entity.title,
        // Labels are found with their task: "bug" finds the tasks labelled bug.
        body: (entity.labels ?? []).map((label) => label.name).sort().join(" "),
      };
    case "comment":
      if (entity.deletedAt || !entity.body) return null;
      return { entity: kind, entityId: entity.id, extension, projectId: entity.projectId, taskId: entity.taskId, title: "", body: entity.body };
    default:
      return {
        entity: kind,
        entityId: entity.id,
        extension,
        projectId: null,
        taskId: null,
        title: entity.name,
        body: [entity.description, ...entity.tasks.map((task) => task.title)].filter(Boolean).join(" "),
      };
  }
}

/** The entities a change wrote: its answer, when that is an entity or a list of them. A change that
 * answers with something else (a count, `{ deleted }`) wrote nothing the index keeps; what it
 * removed (a template) is no longer in `search_entries`, so it is not found. */
function written(change: ActivityRecord): Indexable[] {
  if (isIndexable(change.after)) return [change.after];
  if (Array.isArray(change.after)) return change.after.filter(isIndexable);
  return [];
}

/** Writes again the documents of what a recorded change wrote. Changes to anything else (labels,
 * macros, settings, tokens) leave the index alone. */
export async function indexChange(t: TenantCtx, change: ActivityRecord): Promise<void> {
  for (const entity of written(change)) {
    const doc = documentOf(entity);
    if (doc) await index.upsert(t, doc);
    else await index.remove(t, KIND_OF[entity.type], entity.id);
  }
}
