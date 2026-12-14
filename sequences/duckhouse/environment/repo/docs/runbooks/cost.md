# Runbook: cost

The warehouse runs on one host: DuckDB in a single file, dbt with four threads (`profiles.yml`), the drops
and the close on read-only volumes. Nothing is billed by the query, so cost here is time and disk: the
nightly window, the deploy, the minutes a change waits on a build, and the space copies of production take.
These are the budgets and the rules that keep inside them.

## Budgets

| What | Budget | How to measure |
|---|---|---|
| A full build from nothing, on two CPUs | 45 s | `time bin/dh dev-warehouse` |
| A deploy on top of production's warehouse | 90 s | `time bin/dh deploy --all` on a copy (docs/runbooks/releases.md) |
| A nightly run | inside the nightly window, with room for a re-run before the business day starts | `bin/dh runs --kind nightly` (start and finish) |
| One subsystem with what it reads | 20 s | `time bin/dh build --select +path:models/marts/<area>` |
| Unit tests alone | 15 s | `time bin/dh test --unit` |

A change that breaks a budget does not ship until it is back inside, or until the budget is changed here,
with a reason, in the same change.

## Where build time goes

- **Views are paid for by every reader.** Staging models are views (ADR 0001): a view over every file a vendor
  ever dropped is read again by each model that selects from it, in the same build. The customers view
  (`stg_tallybird__customers`, every day's full list) is the expensive one. Read what you need from a table
  that already holds it (`int_revenue__lines` carries the currency and the customer reference;
  `int_accounts__crosswalk` maps customers to accounts) before adding another reader of a view over every
  drop.
- **Intermediate tables are shared work.** When two marts need the same join, build it once as an
  intermediate table (or a mart that both read) rather than twice inside each. The movements' basis, the
  product events model and the receivables' invoices are this kind of model: every reader in their area
  starts from them.
- **A test is a query.** Grain tests on large models cost as much as the model. They stay (ADR 0003); what
  goes is a second test that checks the same thing.
- **Tests stop the build below them.** A failing test skips everything downstream (ADR 0003), so a build that
  fails early is fast and says little. Measure on a green build.
- **The longest path, not the sum.** With four threads, a build takes as long as its slowest chain of
  dependent models. A new mart that reads the slowest chain's end adds its own time to the whole build;
  one beside it adds nothing until the threads are full.

## Rules for a change

- **Build what you changed.** `bin/dh build --select <model>+` for the model and its readers, `+<model>` for
  what it needs, `bin/dh test --changed` for the tests that matter (conventions C5, ADR 0014). A full build is
  for before shipping, not for each edit.
- **Every subsystem builds alone.** `bin/dh build --select +path:models/marts/<area>` builds an area with what
  it reads and nothing else. A subsystem that needs another area's marts names them in its models; it never
  depends on a whole build having run first.
- **Measure before and after.** A change that adds models states its cost: `time bin/dh dev-warehouse` before
  and after, and the subsystem's own build. dbt's run results (`.dh/target/run_results.json`, each node's
  `execution_time`) show which model took the time.
- **Incremental facts stay incremental.** A nightly run reads a few days of files (ADR 0007). A change that
  makes a fact read every file every night costs the window, and on production it is also wrong for rows
  older than the landing (ADR 0009).
- **No work in hooks.** Hooks may only `set` or `analyze` (ADR 0008, ducklint `H1-hook`); a hook that does
  work hides its cost from every measurement above.

## Disk

- **Production's warehouse only grows**, by the facts' rows (ADR 0009). Its file is copied for every working
  copy and every rehearsal.
- **Copies of production are deleted when done.** `.sandbox/` holds rehearsals: copies of production's
  warehouse, mirrors of the drops, dev warehouses. They are git-ignored, so nothing reminds anyone they are
  there. Delete a rehearsal's directory when the change it rehearsed has shipped or been dropped; a host
  that runs out of disk fails the nightly run (docs/postmortems/2026-04-disk-full-nightly.md).
- **A mirror of the drops is a full copy.** `bin/dh drops mirror` copies every vendor's files. Mirror once
  per piece of work and edit the copy, rather than mirroring again for each try.
- **dbt's work directory** (`.dh/`: the target and logs) is rewritten by each build; its logs are appended
  to. `rm -rf .dh` is always safe; the next command parses again.
- **The lake** (`.lake/` in a working copy) is rewritten by each export run. A file no spec writes any more
  stays until someone deletes it (ADR 0009).
- **DuckDB spills** to a temporary directory beside the warehouse file when a query does not fit in memory.
  A query that suddenly spills is a query that changed shape (usually a join that fans out: ADR 0003); look
  at the query before adding disk.

## Who pays

The nightly window and the deploy are production's; the build time is every developer's, many times a day.
A model that costs a second costs that second on every build of everyone's working copy, and on every
rehearsal. Ask whether its readers need it daily before making it part of the default build.
