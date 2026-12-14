// Search (docs/adr/0013-search.md): what `GET /api/w/:ws/search` takes and answers. A hit names the
// entity it found and where it is; whether it may be shown (archived, switched off, not yours to
// see) was decided when the search ran, from the entity tables, not from the index.
import { Type, type Static } from "@sinclair/typebox";
import { Nullable, Uuid } from "./common.js";
import { ProjectStatus } from "./project.js";
import { TaskState } from "./task.js";

/** What can be found, in the order the search page's filter lists them. */
export const SEARCH_KINDS = ["project", "task", "comment", "project_template"] as const;

export type SearchKind = (typeof SEARCH_KINDS)[number];

export const SearchKindName = Type.Union(SEARCH_KINDS.map((kind) => Type.Literal(kind)));

/** The kinds an extension keeps (the rest are core's): found only where that extension is on. */
export const SEARCH_KIND_EXTENSION: Partial<Record<SearchKind, string>> = {
  comment: "comments",
  project_template: "templates",
};

/** The longest query the API takes, in characters. */
export const SEARCH_QUERY_MAX = 200;

/**
 * The marks around the words that matched in a hit's `snippet` (two private-use characters, so no
 * text a person wrote can contain them): `SNIPPET_OPEN` before a match, `SNIPPET_CLOSE` after it.
 */
export const SNIPPET_OPEN = "";
export const SNIPPET_CLOSE = "";

export const SearchQuery = Type.Object({
  /**
   * The words to find. Every word must match (a word's start is enough for the last one); "quoted
   * words" match as a phrase, -word excludes; `in:KEY` keeps one project, `is:archived` searches
   * archived projects too, `kind:task` (project, task, comment, template) keeps one kind.
   */
  q: Type.String({ minLength: 1, maxLength: SEARCH_QUERY_MAX }),
  /** Only these kinds (comma-separated); `kind:` in the query does the same. */
  kinds: Type.Optional(Type.String({ pattern: "^[a-z_]+(,[a-z_]+)*$" })),
  /** Archived projects and what is in them are left out unless this is true (or `is:archived`). */
  archived: Type.Optional(Type.Boolean()),
  limit: Type.Optional(Type.Integer({ minimum: 1, maximum: 50 })),
  offset: Type.Optional(Type.Integer({ minimum: 0, maximum: 500 })),
});

/** One thing a search found. */
export const SearchHitSchema = Type.Object({
  type: Type.Literal("search_hit"),
  /** `<kind>:<entity id>`: one hit per entity. */
  id: Type.String(),
  kind: SearchKindName,
  entityId: Uuid,
  /** The name or title that matched, or for a comment the title of its task. */
  title: Type.String(),
  /** Where the words matched, with the matches marked (SNIPPET_OPEN, SNIPPET_CLOSE). */
  snippet: Type.String(),
  projectId: Nullable(Uuid),
  projectKey: Nullable(Type.String()),
  projectName: Nullable(Type.String()),
  projectStatus: Nullable(ProjectStatus),
  taskId: Nullable(Uuid),
  taskState: Nullable(TaskState),
  /** Higher is a better match; hits are answered best first. */
  rank: Type.Number(),
});

/** A page of hits, best first. */
export const SearchResultsSchema = Type.Object({
  /** The words as the search read them, without its filters (`in:`, `is:`, `kind:`). */
  query: Type.String(),
  hits: Type.Array(SearchHitSchema),
  /** Whether there are more hits after this page (ask again with `offset`). */
  more: Type.Boolean(),
  /** Kinds that were left out because their extension is switched off here or the person may not see them. */
  hidden: Type.Array(SearchKindName),
});

export type SearchHit = Static<typeof SearchHitSchema>;
export type SearchResults = Static<typeof SearchResultsSchema>;
export type SearchQueryT = Static<typeof SearchQuery>;

export function isSearchKind(value: unknown): value is SearchKind {
  return typeof value === "string" && (SEARCH_KINDS as readonly string[]).includes(value);
}
