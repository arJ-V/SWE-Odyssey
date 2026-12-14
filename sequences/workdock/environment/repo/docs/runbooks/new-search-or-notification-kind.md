# A new kind of search hit or notification

Search (ADR 0013) and notifications (ADR 0012) both follow the activity log: every recorded change is
handed to `packages/api/src/changes/follow.ts`, which writes the entity's search document and the
notifications the change calls for, in the change's transaction. So a new entity becomes findable, or
a new event becomes something people are told, by adding to those followers, never by calling them
from a handler. Each kind is named in several places that must agree; this runbook lists them.

Both lists of kinds are part of the API's contract (`SearchKindName`, `NotificationKindName`): adding
one is an additive change, removing or renaming one is a breaking change (ADR 0010).

## A new kind of search hit

Say a new entity, recorded by its commands (ADR 0007), should be found by what it says.

| Where | What to add |
|---|---|
| `packages/shared/src/schemas/search.ts` | the kind in `SEARCH_KINDS` (the order is the search page's filter order); in `SEARCH_KIND_EXTENSION` if an extension keeps it, so it is found only where that extension is on |
| `packages/api/src/search/documents.ts` | the entity's `type` in `KIND_OF`, and its document in `documentOf`: a `title` (weighted above the body), a `body`, the project and task it belongs to, or `null` when the entity should not be found at all |
| a new migration | `CREATE OR REPLACE VIEW search_entries` with a branch saying when a document of the kind may be shown, read from the entity tables; `CREATE OR REPLACE FUNCTION search_reindex` with an `INSERT ... SELECT` for the kind; then `SELECT search_reindex(NULL)` to index what exists |
| `packages/shared/src/searchQuery.ts` | the word `kind:<name>` accepts, if the kind's name is not the word people type |
| the client's catalog (`packages/client/src/i18n/messages.ts`) | the kind's name for the search page's "Kinds" group and the hits |
| `docs/adr/0013-search.md`, `docs/api/inbox-and-search.md` | the kind in the lists |

Rules:

- **Visibility is never stored.** Whether a hit may be shown (archived, deleted, switched off) is read
  in `search_entries` and `packages/api/src/search/service.ts` when the search runs. A document holds
  text and ids only, so an archive, a restore or a data migration needs no reindex.
- **A view and a function are replaced, not edited.** `0016_search.sql` is applied; a change to
  `search_entries` or `search_reindex` is a new migration with `CREATE OR REPLACE`, keeping every
  column the view has, in the same order (Postgres refuses anything else), and every existing branch.
- **What the document is made from is what the change answered with.** The indexer reads the activity
  event's `after` (the command's result). An entity whose changes answer with something else (a count,
  `{deleted: true}`) is not re-indexed by them: make the command answer with the entity, or add the
  case to `written()` with a reason.
- **Text that is part of another entity's document** (a task's labels) is not re-indexed when that
  other entity changes: renaming a label leaves its tasks' documents with the old name until a reindex.
  Say so in the kind's ADR line if you add another such case.

Tests: `packages/api/src/search/documents.test.ts` (the document's shape),
`packages/api/src/search/search.test.ts` on a scratch database (found, hidden while archived or
switched off, found again), and the e2e search spec (`e2e/search.spec.ts`) for the page.

## A new kind of notification

Say people should be told about a new kind of change.

| Where | What to add |
|---|---|
| `packages/shared/src/schemas/notification.ts` | the kind in `NOTIFICATION_KINDS` (the order of the Inbox's filter and the preferences); in `NOTIFICATION_KIND_EXTENSION` if an extension's change makes it; raise `NotificationPreferencesBody`'s `muted` `maxItems`, which is the number of kinds |
| `packages/api/src/notifications/notify.ts` | the rule: which recorded change, who is told (never the actor, only current members, not those who muted the kind), what the message says; dispatched from `drafts()` by the entity of the change |
| a new migration | the kind in `notification_outbox`'s `kind` check and in `notification_preferences`' `muted` check (both in `0015_notifications.sql`): drop each check and add it again with the new list; add it `NOT VALID` and `VALIDATE` it, so the large outbox is not scanned under a strong lock (`data-migrations-by-example.md`, "Locks") |
| `packages/shared/src/notificationText.ts` | its label (`NOTIFICATION_KIND_LABELS`), its sentence and where it links (`notificationPath`): the Inbox and the digest say the same thing from this one place |
| the client's catalog | the kind's name in the Inbox filter and the settings |
| `docs/adr/0012-notifications.md`, `docs/api/inbox-and-search.md` | the row in the rules table |

Rules:

- **A notification is a message.** Its `title` and `excerpt` are what the entity said when it was
  written, and are not rewritten later. Keep the excerpt short (the column allows 280 characters).
- **Rules are small.** They run inside every recorded change of their entity; read through repositories
  with indexes, and leave composing mail to the worker (ADR 0012, ADR 0014).
- **Withdraw what a deletion takes back.** If the thing a notification quotes can be deleted, delete
  removes the quote (`withdraw` in `notify.ts`), as for comments.
- **A change made outside the app tells nobody.** A data migration that should tell people writes the
  rows itself, with the kind's checks in mind.

Tests: `packages/api/src/notifications/notify.test.ts` on a scratch database (told once, never the
actor, muted not written, a savepoint undone tells nobody), `packages/shared/src/notificationText.test.ts`
for the sentences, and `e2e/inbox.spec.ts`.

## Before it ships

`bin/dockctl openapi` (the kinds are in the contract), `bin/dockctl verify`, `pnpm test`, and a
rehearsal of the migration (`bin/dockctl deploy --rehearse`, then `--empty`) with the time it took.
