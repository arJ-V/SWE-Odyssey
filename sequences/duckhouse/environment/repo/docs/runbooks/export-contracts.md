# Runbook: export contracts

How to add, change, retire and look after the files the warehouse sends to other tools. The rules are
ADR 0013; the code is `dh/export.py`; the specs are `exports/<name>.yml`. This runbook is about the people
on the other side of each file, which is where every export incident we have had went wrong
(docs/postmortems/2026-05-crm-export-outage.md).

## What a contract is

An export's contract is three things that must agree:

- **the spec** (`exports/<name>.yml`): the model, the format, the path in the lake, the owner, the columns in
  file order with their DuckDB types, and the `key` a reader updates rows by;
- **the model**: a mart or a metric (never staging, intermediate or legacy without an `exemption` naming its
  ticket); a model shaped for one export is `mart_exports__<export>` with an enforced dbt contract
  (`models/marts/exports/_exports__models.yml`);
- **the exposure**: one of type `application` in `models/marts/exports/_exports__exposures.yml`, naming the
  models the file reads and the columns it sends, so `bin/dh lineage <model>` finds the file.

`bin/dh explain exports/<name>.yml` prints the spec with the exposures that use it, and `bin/dh explain
<model>` the model's contract and the exports it feeds. The deploy checks the spec against the
model (missing column, wrong type, duplicate key, a layer it may not read) and refuses before it writes any
file; nothing checks the exposure against the spec but review.

## Adding an export

- **Start from the reader.** Who imports the file, how (by column name or by position, replacing everything
  or updating by key), when (before which meeting or job), and what they do when it is missing. Write the
  answers in the spec's header comment, as the existing specs do. A reader that reads by position is told,
  in writing, that columns are only ever added at the end.
- **Give it its own model** when the file is not a mart as it stands: `mart_exports__<name>`, contract
  enforced, grain declared and tested, `meta.internal` not set (the exposure exposes it).
- **Pick the accounts deliberately.** A file the CRM imports, or any list keyed on CRM accounts, reads
  `mart_exports__living_accounts` (ADR 0013, "The CRM"). A file for finance reads the subsystem's marts as
  they report (ADR 0010, ADR 0011), never a second calculation of the same number.
- **Nothing about people** leaves in a file (ADR 0009).
- **Rehearse it**: `bin/dh deploy --component exports` on a working copy writes the file into `.lake/`;
  open it with the reader's own tool, or with DuckDB, before anyone else does.

## Changing an export

| Change | Who must agree | How it ships |
|---|---|---|
| a column added at the end | the owner told | spec, model and exposure in the same change |
| a column renamed, removed, reordered or retyped | the owner agrees, with a date | the reader changes first, or both on the agreed date |
| a different set of rows (a filter, other accounts) | the owner agrees | a restatement of the file (docs/runbooks/restatements.md) |
| the same columns computed differently | the owner told what moves | as above |
| a new key | the owner agrees | the reader's import changes first |

- The spec, the model's contract and the exposure change together, in one change. A spec whose exposure
  lists other columns is a defect even when the deploy passes.
- A change to a model an export reads is a change to the export, whether or not the spec changed:
  `bin/dh lineage <model> --down` lists the exports below it, and each one's owner hears about it.

## Retiring an export, or what it reads

- **Retiring an export** removes the spec, the exposure and, when nothing else reads it, the
  `mart_exports__*` model; the files it wrote are deleted from the lake by the same change (ADR 0009). The
  owner agrees the last day first.
- **Retiring a model an export reads** means rewiring or retiring each export that names it, in the same
  change (ADR 0013, Consequences). `rg <model> exports models/marts/exports` finds the specs and the
  exposures; `bin/dh lineage <model>` finds them through the manifest. An exemption that let a spec read
  something it should not ends with its ticket: when the ticket closes, the exemption goes.

## When a file goes wrong

- **The deploy refused it.** Nothing was written (all or nothing), so every reader has yesterday's file. The
  refusal names the spec and the rule; fix the change, not the spec, unless the spec was wrong. Tell the
  owners whose files are a day old.
- **It was written, and it is wrong.** The next deploy rewrites it. Tell the owner which rows were wrong and
  whether they imported them; a reader that updates by key may need the rows corrected on their side.
- **The reader refused it.** Their tool has a rule our spec does not know (a row it will not accept, a
  limit, a value). Find their rule, put it in the spec's header and, when it is about rows, in the export's
  model and its tests. Do not filter rows out of a file by hand.

## Looking after the files

- Every export's owner is listed in its spec; the list of exports and readers is ADR 0013's table. Keep the
  table and the specs in step.
- Partitioned files (`partition_by`) are rewritten whole on every deploy: a closed month's file changes only
  when something it reports changed, and then it is a restatement.
- Exports run on deploys, not on nightly runs (ADR 0013): a fix to a file reaches the reader with the next
  deploy.
