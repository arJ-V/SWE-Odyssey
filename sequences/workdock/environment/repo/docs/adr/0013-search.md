# ADR 0013: Search

Status: accepted

## Context

Workspaces with a few hundred projects and tens of thousands of tasks outgrew the sidebar and the
project list. People asked for one box that finds a project, a task, a comment or a template by what
it says. The first prototype ran `ILIKE` over each table and decided per hit whether to show it; it
was slow past a few thousand tasks, and every place that hid something (archived projects, deleted
comments, switched-off extensions) had to be repeated in it, and was not.

## Decision

**Postgres full-text search, one table of documents.** `search_documents` (migration 0016) holds, per
entity, its text and the ids it belongs to: a project's name and key, a task's title and its labels'
names, a comment's text, a template's name, description and task titles. Its `document` column is a
generated `tsvector` (`simple` configuration: no stemming, no stop words, so keys and names match as
typed), titles weighted above bodies, with a GIN index.

**Text is kept by the change, visibility is read at query time.**

- Documents are written by the change that wrote the entity, in its transaction: every recorded
  change is offered to the indexer (`packages/api/src/search/documents.ts`) through the activity
  log's followers (`changes/follow.ts`, ADR 0012). A change that is rolled back leaves the index as it
  was. A deleted comment's document is removed.
- **Nothing about whether a document may be shown is stored.** The view `search_entries` reads it
  from the entity tables when the search runs: a project's status, whether a task's project and a
  comment's task still exist, whether a comment is deleted, whether a template is still there. So an
  archive, a restore, a deletion, or a change made by any path at all (a data migration, a restore from
  a backup) is found as it is now, without anyone touching the index.
- What the person may see is decided per request (`packages/api/src/search/service.ts`): the kinds an
  extension keeps (comments, templates; `SEARCH_KIND_EXTENSION`) are found only while that extension
  is on for the request (`request.extensions`), and come back when it is switched on again; archived
  projects, and what is in them, only when asked for (`archived=true` or `is:archived`).

**The query.** `GET /api/w/:ws/search?q=...` (permission `projects.read`) reads the query with
`packages/shared/src/searchQuery.ts`, the same reader the app uses to show what a query will do:

- every word must match; the last one, typed without a space after it, matches as a word's start;
- `"quoted words"` match as a phrase; `-word` leaves out;
- `in:KEY` keeps one project, `is:archived` includes archived projects, `kind:task` (project, task,
  comment, template) keeps one kind;
- hits come best first (`ts_rank_cd`), then most recently written, with a snippet whose matches are
  marked (`SNIPPET_OPEN`, `SNIPPET_CLOSE`: two private-use characters no text can contain).

The answer says which kinds were not searched because their extension is off (`hidden`), so the app
can say so instead of showing an empty page.

**In the app.** The search box in the bar under the top bar opens the search page
(`/w/<slug>/search?q=...`, the address holds the whole search). The command palette offers, below
its commands, the best few hits for what is typed and "Search for ...": commands come first, and
Enter searches only when no command matches.

**Ops.** `dockctl search stats <slug>` counts documents and how many are shown now; `dockctl search
reindex <slug>|--all` rebuilds documents from the entity tables (the database function
`search_reindex`, which migration 0016 also ran once). A reindex is needed only after text changed
outside the app (a rename by hand); it is recorded in `ops_audit`.

## Consequences

- A new kind of entity that should be found needs a document shape in `documents.ts`, a branch in
  `search_entries` that says when it is shown, and a line in `search_reindex`.
- Text changed outside the app is stale until a reindex; visibility never is.
- The index is per workspace and only text: it is not a copy of the data, and dropping it loses
  nothing that `search_reindex` cannot rebuild.
- `simple` matching is literal: "archive" does not find "archived" unless typed as a start
  ("archiv"). We chose predictable over clever; revisit with a language configuration per workspace if
  people ask.
