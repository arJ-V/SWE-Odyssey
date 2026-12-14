# Runbook: a vendor feed, end to end

From the first conversation with a vendor to a number on a dashboard and a file in another team's tool.
docs/runbooks/new-vendor-feed.md has the rules for the source and its staging model; this runbook is the
whole path, and what has to be decided at each layer before the next one is built. The rules are the ADRs;
this says which apply where.

## Before any file arrives

- **Agree the delivery, in writing, in the vendor's doc.** Every vendor has `docs/vendors/<vendor>.md`,
  written when we connected it and dated: the feeds, their layout under the drop root
  (`<vendor>/<feed>/dt=YYYY-MM-DD/<batch>`), the format, one row's meaning, and what the vendor says about
  delivery (how often, how late, whether it re-sends a day, whether it revises a document). The doc records
  what the vendor told us. It is not evidence about the files, and it is never updated to say what the files
  turned out to do: that goes in the source's declarations (ADR 0002).
- **Agree retention.** How long the vendor keeps files in our landing decides whether the warehouse becomes
  the copy of record for anything (ADR 0007, ADR 0009). A feed whose files expire needs an incremental fact
  that never rebuilds what has left the window, and a row in ADR 0009's table. Ask before the contract is
  signed, not after the first files go missing.
- **Agree what is about people.** A column about a person goes no further than staging until ADR 0009
  says where it may go. Settle it with the vendor's first sample, not after the marts exist.
- **Decide the owner.** A feed without a named owner in the team is not connected. The owner answers
  `bin/dh freshness` warnings for it and is who on-call calls (docs/runbooks/on-call.md).

## The source and staging

- The rules are docs/runbooks/new-vendor-feed.md and ADR 0002: a source per feed under the drop root, read
  as text; every column staging reads declared with its kind, clock and sentinels; one staging model per
  source that types, cleans and carries the drop metadata (`dh_drop_meta()`).
- **Learn from all the files.** The declarations are about the vendor's real files, all of them: the first
  partition and the newest, a re-sent day, a day with a correction. Rehearse a late or changed file on a
  mirror (docs/runbooks/sandbox-drops.md) before deciding a clock or a sentinel.
- **Freshness is declared with the source.** A feed that is not daily, or that the vendor delivers late by
  agreement, sets `meta.freshness: {warn_after_days, error_after_days}` on its source; otherwise the default
  policy applies (ADR 0014). `bin/dh freshness --source <source>.<table>` shows the verdict.

## What the feed becomes

Pick the shape from what one row of the vendor's file is, not from what a dashboard wants.

| The vendor sends | It becomes | Rule |
|---|---|---|
| a full list, every day (accounts, customers) | today's dimension and a history derived from the dated drops | ADR 0006: periods, `dh_no_overlap`, no snapshots |
| documents sent again when they change | staging keeps each document once, as its latest revision has it | ADR 0002 (revisions), ADR 0003 (grain) |
| events, appended | an incremental fact | ADR 0007: by arrival, keyed on the vendor's identity of a record, batch deduplicated, `meta.landing` and `meta.event_time` declared |

- **Accounts.** Every model past staging names the account by the CRM's key (conventions C1). A vendor that
  sends account numbers goes through `dh_account_key()`; one that sends its own customer ids goes through a
  crosswalk. A row that matches no account keeps `UNMAPPED`, so the vendor's totals and ours reconcile. Never
  drop it.
- **Time and money.** Instants are naive UTC `*_at_utc`, months and weeks by C2; money is `*_usd` at the
  month's rate by C3. A vendor's own time zone stops at staging.
- **Our own accounts** are flagged, not dropped; the metrics leave them out (C7).

## Metrics, marts and dashboards

- **A number someone will compare with another team's is a metric.** It is registered in the metric layer
  (ADR 0004) with its owner and filters, and every mart that shows it reads it from the metric's model. A
  definition goes into docs/metrics/definitions.md first, agreed with its owner, then into SQL.
- **Marts belong to an area** (`models/marts/<area>/mart_<area>__*`, ADR 0001). A new area gets its own
  `_<area>__models.yml`; a dashboard is an exposure listing the columns it reads, or the mart is marked
  `meta.internal: true` (ADR 0004).
- **Unit tests pin the rules** a few rows can show (ADR 0014), in the area's `_<area>__unit_tests.yml`, with
  made-up rows only.
- **The dictionary.** Each area has a page in docs/dictionary/ that says what one row of each model is, what
  it reads and who reads it. Write it with the models, not after.

## Files to other tools

- An export is a spec and an exposure of type `application` (ADR 0013, docs/runbooks/export-contracts.md).
  A file keyed on CRM accounts reads the CRM's living accounts; a file with a column about a person does not
  ship (ADR 0009).

## Before it ships, and after

- `bin/ducklint check` and `bin/dh build` pass; `bin/dh test --changed` passes; the first deploy is
  rehearsed on a copy of production (docs/runbooks/releases.md). A new feed adds no release step unless it
  changes rows production already holds.
- The cost of the new models is measured (`time bin/dh dev-warehouse`, and `bin/dh build --select
  +<the new marts>`) and stays inside docs/runbooks/cost.md's budgets.
- After the first week, the owner reads `bin/dh freshness` and `bin/dh audit` for the feed and writes in
  the vendor's doc anything the vendor told us that changed. What the files taught us stays in the
  declarations.

## When a vendor changes a feed

- A change the vendor announces is a change to the source's declarations and staging, rehearsed on a mirror
  with the vendor's sample, shipped before the vendor's date.
- A change the vendor did not announce is an incident (docs/runbooks/on-call.md). The models are not
  patched around it until we know whether the vendor meant it: docs/postmortems/2025-09-plover-epoch-change.md
  is what happens when a fix is shipped before that question is asked.
- Disconnecting a feed retires its source, staging, everything that reads it, and the exports that send it
  (`bin/dh lineage <source>.<table> --down`). Rows a fact holds from it are kept (ADR 0009).
