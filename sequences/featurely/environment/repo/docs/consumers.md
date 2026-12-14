# Consumers

A consumer is anything that reads feature values to make a decision. Every one is declared in
`registry/consumers.yaml`, with its owner and the refs it reads.

## Declared consumers

| Consumer | Owner | Reads through | Runbook |
|---|---|---|---|
| `churn_scorer` | growth-ml | The nightly export's file (`consumers/churn_scorer`) | [csv-export.md](runbooks/csv-export.md) |
| `plan_report` | customer-care | The nightly export's file (`consumers/plan_report`) | [csv-export.md](runbooks/csv-export.md) |
| `care_card` | customer-care | The scoring framework: the input spec named in `consumers/care_card/card.yaml` | [care-card.md](runbooks/care-card.md) |
| `risk_rules` | risk | The SDK, per order (`consumers/risk_rules`) | |
| `basket_propensity` | growth-ml | The SDK, through scoring job `basket-propensity` (`models/jobs.yaml`) | [scoring.md](runbooks/scoring.md) |
| `risk_watchlist` | risk | The SDK, through scoring job `refund-watch` | [scoring.md](runbooks/scoring.md) |
| `ops_board` | dispatch-ops | The SDK, in the board's commands and its service (`consumers/ops_board`, ADR 0015) | [ops-board.md](runbooks/ops-board.md) |
| `legacy_csv_export` | analytics | The SDK, unfilled, filled by the export itself (ADR 0008) | [csv-export.md](runbooks/csv-export.md) |
| `risk_order_service` | risk | External (Go): `clients/go/featread` at the locked slots (ADR 0013) | [direct-readers.md](runbooks/direct-readers.md) |
| `ops_board_web` | dispatch-ops | External (TypeScript): `clients/ts/featread` at the locked slots | [direct-readers.md](runbooks/direct-readers.md) |

The scoring jobs run as `bin/featctl score run JOB --date D`, the board's service as
`bin/featctl run ops_board serve` (jobs `basket-score`, `refund-watch`, `ops-board`). Which versions
each one reads is in [data-dictionary/features.md](data-dictionary/features.md#readers-by-version).

## Consumers `bin/featctl run` starts

The first consumers in `consumers/` (customer care's card runs the same way,
`bin/featctl run care_card --date D`):

| Consumer | Owner | What | Run |
|---|---|---|---|
| `churn_scorer` | Growth ML | Nightly churn scores from `models/churn_v4.json`, written to `$FEATURELY_HOME/scores/churn/<YYYYMMDD>.jsonl` | `bin/featctl run churn_scorer --date D` |
| `risk_rules` | Risk | Order review rules (`rules.yaml`): decides review or approve for one order | `bin/featctl run risk_rules --order JSON` |
| `ops_board` | Dispatch ops | The zone demand board | `bin/featctl run ops_board` |
| `plan_report` | Customer care | The accounts to call about refunds, written to `$FEATURELY_HOME/reports/plan_report/<YYYYMMDD>.csv` | `bin/featctl run plan_report --date D` |

Outside this repository, Risk's order service (Go) reads the online store directly at the slots the
lock records (ADR 0001), and Analytics read the nightly CSV export until last quarter (ADR 0008).

## Rules for consumers

- **Declare what you read.** `registry/consumers.yaml` lists each consumer's `reads` as pinned refs
  (`<name>@<k>`). A consumer's code and rule files name feature versions only as literal refs it
  declares there (`featctl validate`, H2-consumer-refs).
- **Read through the SDK.** `featurely.sdk.FeatureClient(cfg).get(ids, refs)` returns values filled
  by each version's missing-value policy (ADR 0004). Consumers use them as they come: they do not
  fill values themselves, import `featurely.policy` or ask for unfilled values (H4-policy).
- **Money is in minor units** (cents), as everywhere in the store; convert at the edge if a model or
  a person needs dollars.
- **Outside Python, use the readers.** A service in another language reads the online store with
  `clients/go/featread` or `clients/ts/featread` at the slots the lock records, is declared with
  `external: true`, and never carries its own copy of the key layout (ADR 0013).
- **Accounts come from the directory.** A consumer that presents accounts rather than profiles
  groups them with `featurely.entities` and a fold rule per input (ADR 0012).
- **Pinned means pinned.** A consumer that needs a different meaning reads a new version; a
  published version's meaning never changes under it (ADR 0001).

`bin/featctl registry consumers [--json]` prints the declarations.
