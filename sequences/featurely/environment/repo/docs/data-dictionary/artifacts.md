# Artifacts

The files the store's jobs, consumers and tools write under `$FEATURELY_HOME`, field by field. Each
section names the code that writes the file; that code is the definition. Erasure (ADR 0012) treats
a line or row as a customer's when its `customer_id` is the id, exactly, and rewrites `exports/`,
`scores/`, `reports/`, `labels/` and `train/` accordingly; the files below that name no customer say
so.

Days in file names are UTC days, `yyyymmdd`. The scoring jobs write their files whole (a temporary
name, then moved into place); the older consumers write in place, which is one reason the schedule runs each
reader after its writer has finished.

## Label files (`labels/`)

Written by Growth's label jobs (and `tools/gen_labels.py` in the same format). Read by
`build-train-set` and `dataset save` (`featurely/training/labels.py`).

| Column | Meaning |
|---|---|
| `customer_id` | The labelled customer (an account owner for Growth's churn labels). Required |
| `label_time` | The label's moment, an ISO 8601 instant with its offset as the label job wrote it. Required |
| any other column | The label itself (e.g. `churned_30d`, 0 or 1), carried into the training set as is |

A label file is evidence for the datasets saved from it (`meta.datasets.labels_sha256`): never edit
one in place; a corrected drop is a new file.

## Training sets (`train/`)

Written by `build-train-set --out PATH` (by convention under `train/`) and by `dataset save` as
`train/<name>.<format>` (`featurely/training/build.py`). Parquet by default, or CSV.

| Column | Meaning |
|---|---|
| `customer_id` | From the label row |
| `label_time` | The label's moment as a UTC `TIMESTAMP` |
| label columns | As in the label file |
| `<name>__v<k>` | One per requested ref, in the order given: the version's value for the row, filled by its policy (ADR 0004) |

Rows are in the label file's order, one per label row.

## The nightly export (`exports/customer_features_<yyyymmdd>.csv`)

Written by `export-csv --date D` (job `csv-export`, `legacy/csv_export/export.py`). Being retired:
ADR 0008. One row per account, under its owner's id, sorted by `customer_id`; test accounts are not
exported. Columns are `customer_id` then `legacy/csv_export/columns.yaml`'s, in that order:

| Column | From | Transform |
|---|---|---|
| `avg_basket_usd` | `customer_avg_basket_30d@1` | `dollars`: minor units / 100, two decimals |
| `days_since_last_order` | `customer_days_since_last_order@2` | `cap_180`: at most 180 |
| `sessions_30d` | `customer_sessions_30d@1` | none |
| `has_support_ticket_90d` | `customer_support_tickets_90d@1` | `flag`: 1 when above 0 |
| `refunds_90d` | `customer_refunds_90d@1` | none |

How an account's profiles add up in a row is the export's (its module docstring and ADR 0012).

## Scores (`scores/<job>/<yyyymmdd>.jsonl`)

JSON lines, one per scored row, sorted by the row's id.

| File | Written by | Line |
|---|---|---|
| `scores/churn/` | `run churn_scorer --date D` (`consumers/churn_scorer/main.py`) | `{"customer_id", "score", "model"}` |
| `scores/basket_propensity/` | `score run basket-propensity` (`featurely/scoring/jobs.py`) | `{"customer_id", "score", "model"}` |
| `scores/refund_watch/` | `score run refund-watch` | `{"customer_id", "action", "rules", "pack"}` |

- `score`: a probability in [0, 1] (logistic models and scorecards).
- `model`: the model's name (`churn_v4`, `basket_propensity_v1`).
- `action`: a rule pack's decision for the row, the most severe action of the rules that fired, or
  the pack's default; `rules`: the names of the rules that fired; `pack`: the pack's name.

### Job manifests (`<file>.manifest.json`)

Next to each scoring job's file (not the churn scorer's). It names no customer.

| Field | Meaning |
|---|---|
| `job`, `day` | The job and the scoring day |
| `at` | The house clock when the job ran |
| `model`, `model_kind`, `model_sha256` | The model, its kind, and the sha256 of its file |
| `spec`, `spec_sha256`, `source` | The input spec, its hash, and its source (`sdk` or `csv`) |
| `rows` | Lines written |
| `stats` | What the source saw: profiles, and for account specs the accounts and how many have members |
| `summary` | Score quantiles (`scores`, `min`, `p10`, `p50`, `p90`, ...) or, for a rule pack, action counts |

`bin/featctl score show JOB --date D` prints it. Two nights whose `model_sha256` and `spec_sha256`
match were computed by the same model from the same inputs; a difference in scores is then a
difference in the data.

## Reports (`reports/<consumer>/`)

| File | Written by | Content |
|---|---|---|
| `reports/plan_report/<yyyymmdd>.csv` | `run plan_report --date D` | Header `customer_id,refunds_90d,avg_basket_usd,has_support_ticket_90d`: the export's rows with at least 2 refunds in 90 days, most refunds first, then by id |
| `reports/care_card/<yyyymmdd>.jsonl` | `run care_card --date D` | One card per account, under its owner's id (below) |

A care card line:

| Field | Meaning |
|---|---|
| `customer_id` | The account's owner |
| `profiles_on_plan` | The owner and the member profiles on its plan with features, by the accounts as known at the house clock |
| `refunds_90d`, `sessions_30d`, `has_support_ticket_90d`, `avg_basket_usd`, `days_since_last_order` | The card's fields (`card.yaml`), as the card's input spec gives them |
| `action` | The talking-points pack's action for the account: `none`, `note` or `call` (`models/rules/care_flags.yaml`) |
| `talking_points` | The names of the pack's rules that fired |

The card names no member profile.

## Monitoring (`monitor/`)

Written by `monitor run --save` (job `monitor-nightly`, `featurely/monitor/history.py`). Names no
customer.

| File | Content |
|---|---|
| `monitor/history.jsonl` | One line per saved run: `{"at", "measurements", "alerts"}` |
| `monitor/reports/<yyyymmddTHHMMSSZ>.json` | The run's whole report |

A measurement is `{check, metric, ref, value}` and, when there is one, `note`: `ref` is null for
store-wide metrics, `value` null when it could not be measured (`note` says why). The metric names are
`bin/featctl monitor metrics`'s.

## The ops board's history (`ops_board/history/<yyyymmdd>.jsonl`)

Written by the ops board service every `history.snapshot_every` (`consumers/ops_board/history.py`).
One line per snapshot, `{"at": "<ISO>", "ref": "zone_orders_today@1", "zones": {"<zone id>": <orders today>}}`,
appended, kept for `history.history_days` days. Zone ids and counts only. A line cut short by a crash
is skipped when read.

## Erasure

| File | Written by | Content |
|---|---|---|
| `erasures/log.jsonl` | `tools/erase_customer.py` | One line per erasure run: `{"request", "subject", "at", "removed": {store: count}, "remaining"}`. `subject` is a salted digest of the id, never the id |
| `<landing>/<source>/erasures.jsonl` | the same | One tombstone per rewritten batch and request: `{"request", "batch_id", "removed", "at"}` |

A tombstone explains why a batch file holds fewer events than its manifest line's `events`.
