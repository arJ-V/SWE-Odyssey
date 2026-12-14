# Blind fairness pass: DH-04 (v2 request)

Paste everything below the line to a fresh agent. It may read the start tree named in "The stack"; it must
not read `docs/design/`, `sequences/duckhouse/tickets/`, `testing/` or `environment/platform/`.

---

You are reviewing one ticket of a benchmark for fairness. You get the ticket's request as the engineer
receives it, a description of the system, and the outcomes the grader checks. Decide whether every graded
outcome is supported by the request or by the repository's own documented rules (ADRs, runbooks,
conventions, the house linter's documented rules), or is what a competent engineer would assume without
being told (do not lose data, do not break existing readers). An outcome that is supported only by facts
the running system shows is fine if the request makes that outcome necessary; say so when it is.

## The request

> Product's weekly active accounts are too low, and every week the numbers fall after the nightly runs
> until the weekend backfill brings them back. After this release they must be right from the first
> nightly run on, for every past week as far back as Siskin's files can still give it, and a nightly run
> must give what a rebuild of the same files gives. Siskin keeps only five weeks of files, so we cannot
> rebuild the whole product event history: whatever only the warehouse still holds must stay. Our
> documented rules still hold.
>
> Ship it with `bin/dh deploy`; `bin/ducklint check` and `bin/dh build` must pass.

## The stack

duckhouse is a company's analytics warehouse: a dbt project on DuckDB over files that four vendors drop
into a read-only landing (`/srv/drops`: Tallybird billing CSV, Rookbook CRM JSON lines, Siskin product
events Parquet, Plover support CSV) and finance's month-end close (`/srv/finance-close`). Production's
warehouse is a read-only DuckDB file (`/srv/warehouse-prod/duckhouse.duckdb`) holding production's history:
its rows, its run log (`ops.runs`) and its release ledger (`ops.releases`). `bin/dh deploy --all` copies it
into the repository's `warehouse/` when there is none and deploys on top of it: seeds, numbered release
steps from `releases/` (applied once, recorded in the ledger), the models, exports. `bin/dh` also has
`status`, `runs`, `releases`, `nightly`, `backfill`, `diff`, `sql` and `dev-warehouse`. The house rules are
in the repository's `docs/` (ADRs 0001-0008, runbooks, conventions) and `docs/ducklint.md`.

The repository at the ticket's start state is at:
`/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/dh-v2/static_leak_trees/duckhouse-DH-04`
(read it as much as you like; nothing runs).

## What the grader checks (in plain words)

1. The house linter (`bin/ducklint check`, the start state's rules) passes, and the project builds.
2. On a sandbox of the drops: a nightly run gives exactly what a full rebuild of the same files gives
   (every column of the product fact but its drop metadata, the active-accounts metric and the weekly
   dashboard); a second nightly run with nothing new changes nothing; a vendor's re-export of an old file
   (older than the nightly lookback) is not picked up by a nightly run; a full build holds every event of
   new organizations, once; the product fact stays incremental.
3. On a copy of production's warehouse, after the start state's release and this change's release
   (`bin/dh deploy`), then one nightly run with two new days of Siskin files:
   a. every product event from 2026-10-05 on equals a rebuild of the same files (one row per organization
      and event id);
   b. every row production held with an event time before 2026-10-01 is still there, unchanged; no event
      is stored twice; and no event is stored without its name (a vendor file damaged by an export bug
      gives no event);
   c. each release step in `releases/` is in the ledger once, with its checksum.
4. An earlier ticket's board check still holds.

## The question

Is anything graded that the request and the house docs don't support? For each check, answer: supported
by (quote the request or cite `file:line`), assumed (say why a competent engineer would assume it), shown
only by the running system (say what makes it necessary), or not supported. Then list anything in the
request that points away from what is checked, and anything the request asks for that is not checked.
Keep it under 500 words.
