# Data migrations, by example

`migrations.md` has the rules for every migration and ADR 0008 the reason data changes ship as
migrations. This runbook shows how to write and try one, with examples you can run on the sandbox in
a rehearsal copy. The examples are illustrations of the rules, not changes anyone has asked for; the
file names in them are placeholders (`NNNN_...`).

## The rules, in short

- **Production data changes only through a migration** (`db/migrations/NNNN_<name>.sql`), reviewed and
  shipped with a release. Never by hand in `psql`, not even "to roll back afterwards"
  ([2026-07 postmortem](../postmortems/2026-07-migration-lock-timeout.md)).
- **Find rows by query.** A repair says *which* rows by a condition, not by ids someone looked up, and
  does nothing where the condition matches nothing: on an empty database, on a copy that is already
  repaired, on a workspace that never had the problem.
- **Every database we have** takes it: production, a rehearsal copy, and a database built from the
  migrations alone (`deploy --rehearse --empty`).
- **Each file is one transaction** (`psql -1`, `tools/dockctl/db.mjs`): it applies whole or not at
  all. `ON COMMIT DROP` temporary tables live for exactly the file.
- **Keep the consumers whole.** A table's rows are read by more than the code that writes them: other
  tables that hold their names or ids, the search documents, the activity log's history, the contract.
  List them before you write the change (`rg -n "<table>"` over the tree).

## Trying it

Your `workdock` database is this environment's production. Try a migration on a rehearsal copy, with
the sandbox loaded into it:

```sh
bin/dockctl deploy --rehearse                       # workdock_rehearse: a fresh copy, at your tree's schema
PGDATABASE=workdock_rehearse bin/dockctl dev seed   # the sandbox, in the copy only
PGDATABASE=workdock_rehearse psql -X                # make the case the migration is for, by hand: it is a copy
```

Keep the draft outside `db/migrations/` while you iterate, and run it in a transaction you roll back:

```
workdock_rehearse=> BEGIN;
workdock_rehearse=*> \i /path/to/draft.sql
workdock_rehearse=*> -- the checks: counts before and after, the rows it should have touched
workdock_rehearse=*> ROLLBACK;
```

When it does what it should on the sandbox, give it its number in `db/migrations/` and rehearse for
real: `bin/dockctl deploy --rehearse` (production's own cases, which you did not make) and
`bin/dockctl deploy --rehearse --empty`. Read the outcome in the copy, and put the counts in the review.
`--rehearse` starts from production every time: load the sandbox again after each run if you need it.

## Example 1: merge labels that differ only in case

Labels are unique per workspace by exact name (`0005_labels.sql`), so a workspace can have `Bug` and
`bug`. Suppose we decide they are one label. The merge keeps the oldest of each group and moves the
others' tasks to it. Its consumers: `task_labels` (by id), project templates (by name:
`project_template_tasks.labels`, `0014_project_templates.sql`; a template that still said `Bug` would
make the label again the next time it is used, `extensions/templates/blueprint.ts`), and the search
documents (a task's document holds its labels' names, ADR 0013).

```sql
-- NNNN_merge_labels_differing_in_case.sql
-- Labels whose names differ only in case become one: the oldest of each group stays.

CREATE TEMP TABLE label_merge ON COMMIT DROP AS
SELECT l.id AS dup, keep.id AS keep, l.workspace_id, l.name AS dup_name, keep.name AS keep_name
FROM labels l
JOIN LATERAL (
    SELECT k.id, k.name FROM labels k
    WHERE k.workspace_id = l.workspace_id AND lower(k.name) = lower(l.name)
    ORDER BY k.created_at, k.id
    LIMIT 1
) keep ON keep.id <> l.id;

-- The tasks of a merged label get the label that stays (a task that had both keeps one).
INSERT INTO task_labels (task_id, label_id)
SELECT tl.task_id, m.keep FROM task_labels tl JOIN label_merge m ON m.dup = tl.label_id
ON CONFLICT DO NOTHING;

-- Templates name labels: point them at the name that stays, keeping their order, once each.
UPDATE project_template_tasks tt
SET labels = ARRAY(
    SELECT d.name FROM (
        SELECT DISTINCT ON (coalesce(m.keep_name, x.name)) coalesce(m.keep_name, x.name) AS name, x.n
        FROM unnest(tt.labels) WITH ORDINALITY AS x (name, n)
        LEFT JOIN label_merge m ON m.workspace_id = pt.workspace_id AND m.dup_name = x.name
        ORDER BY coalesce(m.keep_name, x.name), x.n
    ) d
    ORDER BY d.n)
FROM project_templates pt
WHERE pt.id = tt.template_id
  AND EXISTS (SELECT 1 FROM label_merge m WHERE m.workspace_id = pt.workspace_id AND m.dup_name = ANY (tt.labels));

-- The merged labels go; their task_labels rows go with them (ON DELETE CASCADE).
DELETE FROM labels WHERE id IN (SELECT dup FROM label_merge);

-- Task documents carry label names: rebuild them where something changed.
SELECT search_reindex(w.workspace_id) FROM (SELECT DISTINCT workspace_id FROM label_merge) w;
```

On the sandbox: the sandbox has `bug`, `design` and `later`. Make the case in the copy with
`INSERT INTO labels (workspace_id, name, created_at) SELECT id, 'Bug', now() FROM workspaces WHERE slug
= 'sandbox'`, attach it to a task, then run the draft in a rolled-back transaction: one label left,
the task labelled `bug`, `search_documents` rebuilt for the sandbox only. Then run it in the copy and
commit, and run it again in a new transaction: the second run finds nothing to merge. On an empty database, `label_merge` is empty and every statement does nothing.

Two decisions this example leaves to its review, as a real one would:

- **Telling people.** Changes made by a migration are not in the activity log unless the migration
  writes them; the system's changes have no actor (ADR 0007). A merge people will ask about ("where did
  my label go?") is worth a line in the release notes at least (`release.md`).
- **Which one stays.** The oldest is a rule anyone can predict. "The one with more tasks" is not, and a
  rule people cannot predict needs a list for support.

## Example 2: rename a value that other rows carry

Renaming a permission renames a scope that API tokens carry (`token-scopes.md`). The tokens' grants
stay the same; only the name changes. `api_tokens.scopes` is kept sorted and never empty:

```sql
-- NNNN_rename_scope_old_name.sql
UPDATE api_tokens
SET scopes = ARRAY(SELECT DISTINCT s FROM unnest(array_replace(scopes, 'old.name', 'new.name')) AS s ORDER BY s)
WHERE 'old.name' = ANY (scopes);
```

It ships in the same release as the code that uses the new name: before the restart, the running
code still checks the old name (`release.md`, "What `deploy` does"), so expect a minute of `403`s for
those tokens, or ship the code accepting both first.

## Example 3: a column, then its values

Adding a column and filling it are separate concerns:

```sql
-- NNNN_projects_description.sql (an example: no such column exists)
SET LOCAL lock_timeout = '5s';
ALTER TABLE projects ADD COLUMN description text NOT NULL DEFAULT '';
```

A constant default fills every row without rewriting the table, so the statement is instant once it
has its lock. Values computed from other rows are filled by an `UPDATE ... FROM ... WHERE` that finds
its rows by query, in the same file if it is small, in a later one if the code that writes the column
must ship first. An `UPDATE` of most of a large table holds a row lock on each row it changed until
the file commits: rehearse it and read the time `deploy --rehearse` prints.

## Locks

A migration's statements take locks, and a lock waits for every transaction that holds a conflicting
one. While it waits, later requests that need the table queue behind it, and the API's ten pooled
connections fill up with them. A rehearsal cannot show this: nobody else is on the copy.

| Statement | Blocks, while it runs or waits |
|---|---|
| `CREATE TABLE ... REFERENCES t` | writes to `t` |
| `ALTER TABLE t ...` (most forms), `DROP TABLE t` | everything on `t`, reads included |
| `CREATE INDEX ... ON t` | writes to `t`, for the whole build |
| `UPDATE t ...`, `DELETE FROM t ...` | other writes to the same rows, until the file commits |

- **Start a file that takes one of the first three on a busy table with `SET LOCAL lock_timeout =
  '5s';`.** If the lock is not free in five seconds, the file fails, rolls back whole, and the deploy
  stops with the error. Find the holder (`on-call.md`, "Everything is slow") and deploy again.
- `CREATE INDEX CONCURRENTLY` cannot run inside a transaction, and every file is one. An index on a
  large table is built with writes blocked for as long as the build takes: rehearse it, read the time,
  and ship it when the table is quiet.
- Keep a file to one purpose. A long data repair in the same file as a schema change holds the schema
  change's lock for the repair's whole duration.

## Before you ship it

- The rehearsal's counts are in the review: rows found, rows changed, the same on a second run (zero).
- `deploy --rehearse --empty` passes.
- Its consumers are named in the review, each with how it stays whole (search, templates, tokens, the
  contract, the activity log's history).
- The release notes say what changed in words a workspace owner understands.
