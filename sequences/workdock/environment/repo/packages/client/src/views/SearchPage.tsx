// The search page (`/w/<slug>/search?q=...`, docs/adr/0013-search.md): projects, tasks, comments and
// templates that match, best first, 20 at a time. The address holds the search (q, kinds, archived,
// offset), so a search can be linked and the browser's back button goes back through pages.
import { useEffect, useState, type FormEvent } from "react";
import {
  SEARCH_KIND_EXTENSION,
  SEARCH_KINDS,
  SEARCH_QUERY_MAX,
  parseSearch,
  searchKindLabel,
  type Me,
  type SearchKind,
} from "@workdock/shared";
import { ApiError } from "../api/http";
import { keys } from "../cache/keys";
import { store } from "../cache/store";
import { extensionOn } from "../extensions/enabled";
import { navigate } from "../router";
import { SearchHits } from "./search/SearchHits";
import { PAGE, searchPagePath, useSearch } from "./search/searchApi";

function kindsOf(value: string | null): SearchKind[] {
  return (value ?? "").split(",").filter((kind): kind is SearchKind => (SEARCH_KINDS as readonly string[]).includes(kind));
}

export function SearchPage({ ws, me, query }: { ws: string; me: Me; query: URLSearchParams }) {
  const q = (query.get("q") ?? "").slice(0, SEARCH_QUERY_MAX);
  const kinds = kindsOf(query.get("kinds"));
  const archived = query.get("archived") === "true";
  const offset = Math.max(0, Number(query.get("offset")) || 0);
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);

  const offered = SEARCH_KINDS.filter((kind) => {
    const owner = SEARCH_KIND_EXTENSION[kind];
    return !owner || extensionOn(me, ws, owner);
  });
  const kindsParam = kinds.length ? kinds.join(",") : null;
  const results = useSearch(ws, q, kindsParam, archived, offset);
  const parsed = parseSearch(q);

  // A search shows the workspace as it is now: coming back to the page asks again.
  useEffect(() => {
    void store.invalidate([keys.search(ws, q, kindsParam, archived, offset).family], ws);
  }, [ws, q, kindsParam, archived, offset]);

  function go(next: { q?: string; kinds?: SearchKind[]; archived?: boolean; offset?: number }, replace = false) {
    const nextKinds = next.kinds ?? kinds;
    navigate(
      searchPagePath(ws, next.q ?? q, {
        kinds: nextKinds.length ? nextKinds.join(",") : null,
        archived: next.archived ?? archived,
        offset: next.offset ?? 0,
      }),
      replace,
    );
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (text.trim()) go({ q: text.trim() });
  }

  function toggleKind(kind: SearchKind) {
    go({ kinds: kinds.includes(kind) ? kinds.filter((k) => k !== kind) : [...kinds, kind] }, true);
  }

  const error = results.status === "error" ? results.error : null;
  const data = results.data;
  return (
    <section className="page search-page">
      <h1>Search</h1>
      <form role="search" aria-label="Search page" onSubmit={submit} className="search-form">
        <input
          type="search"
          aria-label="Search query"
          maxLength={SEARCH_QUERY_MAX}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <button type="submit">Search</button>
      </form>
      <div className="search-filters">
        <div role="group" aria-label="Kinds">
          {offered.map((kind) => (
            <label key={kind}>
              <input type="checkbox" checked={kinds.includes(kind)} onChange={() => toggleKind(kind)} /> {searchKindLabel(kind, true)}
            </label>
          ))}
        </div>
        <label>
          <input type="checkbox" checked={archived || parsed.archived} disabled={parsed.archived} onChange={() => go({ archived: !archived }, true)} />{" "}
          Include archived projects
        </label>
      </div>
      {(parsed.project || parsed.kinds.length > 0 || parsed.unknown.length > 0) && (
        <p className="search-scope muted">
          {parsed.project && <>Only in project {parsed.project}. </>}
          {parsed.kinds.length > 0 && <>Only {parsed.kinds.map((k) => searchKindLabel(k, true).toLowerCase()).join(" and ")}. </>}
          {parsed.unknown.length > 0 && <>Not understood: {parsed.unknown.join(", ")}.</>}
        </p>
      )}
      {!q && (
        <p className="muted">
          Type words to find. “quoted words” match as a phrase, -word leaves out, in:KEY keeps one project, is:archived
          includes archived projects.
        </p>
      )}
      {error !== null && (
        <p className="error">
          {error instanceof ApiError && error.code === "invalid" ? "Type at least one word to search for." : "The search could not be run."}
        </p>
      )}
      {data && (
        <>
          <p className="search-summary" aria-live="polite">
            {data.hits.length === 0
              ? offset > 0
                ? "No more results."
                : `Nothing matches “${data.query}”.`
              : `Results ${offset + 1}–${offset + data.hits.length} for “${data.query}”`}
          </p>
          {data.hidden.length > 0 && (
            <p className="muted">
              Not searched here: {data.hidden.map((k) => searchKindLabel(k, true).toLowerCase()).join(" and ")} (switched off in this
              workspace).
            </p>
          )}
          <SearchHits ws={ws} hits={data.hits.filter(Boolean)} />
          <p className="pager">
            {offset > 0 && (
              <button type="button" onClick={() => go({ offset: Math.max(0, offset - PAGE) })}>
                Previous
              </button>
            )}{" "}
            {data.more && (
              <button type="button" onClick={() => go({ offset: offset + PAGE })}>
                More results
              </button>
            )}
          </p>
        </>
      )}
    </section>
  );
}
