// Running a search (docs/adr/0013-search.md): reads the query, decides which kinds the person may
// find here, and asks the index. What may be shown is decided now, for this request:
//
//   - a kind an extension keeps (comments, templates) only while that extension is on for the
//     request (`request.extensions`, the access the request was given), so a switched-off
//     extension's data is not found, and is found again when it is switched back on;
//   - archived projects, and the tasks and comments in them, only when the person asks for them;
//   - everything else from the entity tables as they are now (search_entries).
import {
  AppError,
  SEARCH_KIND_EXTENSION,
  SEARCH_KINDS,
  hasSearchWords,
  isSearchKind,
  parseSearch,
  searchText,
  type SearchKind,
  type SearchQueryT,
  type SearchResults,
} from "@workdock/shared";
import type { TenantCtx } from "../db/tenant.js";
import * as index from "../repos/search.js";

const DEFAULT_LIMIT = 20;

/** The kinds a request may find: core's always, an extension's while it is on. */
export function findableKinds(extensions: readonly string[]): { findable: SearchKind[]; hidden: SearchKind[] } {
  const findable: SearchKind[] = [];
  const hidden: SearchKind[] = [];
  for (const kind of SEARCH_KINDS) {
    const owner = SEARCH_KIND_EXTENSION[kind];
    (owner && !extensions.includes(owner) ? hidden : findable).push(kind);
  }
  return { findable, hidden };
}

/** The kinds of a `kinds` parameter, unknown names refused. */
function kindsParameter(list: string | undefined): SearchKind[] {
  if (!list) return [];
  const names = [...new Set(list.split(","))];
  const bad = names.filter((name) => !isSearchKind(name));
  if (bad.length) throw new AppError("invalid", 400, { field: "kinds", unknown: bad });
  return names as SearchKind[];
}

export async function search(t: TenantCtx, extensions: readonly string[], input: SearchQueryT): Promise<SearchResults> {
  const parsed = parseSearch(input.q);
  if (!hasSearchWords(parsed)) throw new AppError("invalid", 400, { field: "q", reason: "no_words" });
  const asked = [...new Set([...kindsParameter(input.kinds), ...parsed.kinds])];
  const { findable, hidden } = findableKinds(extensions);
  const kinds = asked.length ? findable.filter((kind) => asked.includes(kind)) : findable;
  const limit = input.limit ?? DEFAULT_LIMIT;
  const result =
    kinds.length === 0
      ? { hits: [], more: false }
      : await index.find(t, {
          words: parsed.words,
          phrases: parsed.phrases,
          prefix: parsed.prefix,
          excluded: parsed.excluded,
          kinds,
          extensions: [...extensions],
          includeArchived: Boolean(input.archived) || parsed.archived,
          projectKey: parsed.project,
          limit,
          offset: input.offset ?? 0,
        });
  return {
    query: searchText(parsed),
    hits: result.hits,
    more: result.more,
    hidden: asked.length ? hidden.filter((kind) => asked.includes(kind)) : hidden,
  };
}
