// Search in the app (docs/adr/0013-search.md): where a hit leads, the search page's address, and
// the query through the house cache.
import type { SearchHit, SearchResults } from "@workdock/shared";
import { http } from "../../api/http";
import { keys } from "../../cache/keys";
import { useQuery } from "../../cache/useQuery";

/** Where a hit leads: a project, a project with a task open (and a comment of it), a template. */
export function hitPath(ws: string, hit: SearchHit): string {
  const base = `/w/${encodeURIComponent(ws)}`;
  if (hit.kind === "project_template") return `${base}/templates?template=${encodeURIComponent(hit.entityId)}`;
  if (!hit.projectKey) return `${base}/projects`;
  const project = `${base}/p/${encodeURIComponent(hit.projectKey)}`;
  if (hit.kind === "task") return `${project}?task=${encodeURIComponent(hit.entityId)}`;
  if (hit.kind === "comment" && hit.taskId) {
    return `${project}?task=${encodeURIComponent(hit.taskId)}&comment=${encodeURIComponent(hit.entityId)}`;
  }
  return project;
}

/** The search page's address for a query. */
export function searchPagePath(ws: string, q: string, options: { kinds?: string | null; archived?: boolean; offset?: number } = {}): string {
  const params = new URLSearchParams({ q });
  if (options.kinds) params.set("kinds", options.kinds);
  if (options.archived) params.set("archived", "true");
  if (options.offset) params.set("offset", String(options.offset));
  return `/w/${encodeURIComponent(ws)}/search?${params}`;
}

function apiPath(ws: string, q: string, kinds: string | null, archived: boolean, offset: number, limit: number): string {
  const params = new URLSearchParams({ q, limit: String(limit) });
  if (kinds) params.set("kinds", kinds);
  if (archived) params.set("archived", "true");
  if (offset) params.set("offset", String(offset));
  return `/api/w/${encodeURIComponent(ws)}/search?${params}`;
}

export const PAGE = 20;

export function useSearch(ws: string, q: string, kinds: string | null, archived: boolean, offset: number) {
  return useQuery(keys.search(ws, q, kinds, archived, offset), () =>
    q.trim() ? http.get<SearchResults>(apiPath(ws, q, kinds, archived, offset, PAGE)) : Promise.resolve(null),
  );
}

/** The palette's few hits for what is typed. */
export function usePaletteSearch(ws: string, q: string) {
  return useQuery(keys.paletteSearch(ws, q), () => http.get<SearchResults>(apiPath(ws, q, null, false, 0, 5)));
}
