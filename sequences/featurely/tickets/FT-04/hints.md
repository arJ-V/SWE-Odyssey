- Consumers read values the SDK has already filled by each version's missing-value policy; the gate
  (H4-policy) rejects a consumer that uses the policy module itself or asks the SDK for `fill=False`.
- The SDK fills batch values in its own code, and that fill turns a `constant` policy into 0.
  `customer_avg_basket_30d@1`'s policy is constant 4150.0, and `customer_days_since_last_order@2`'s is
  constant 365.
- The export read the five refs unfilled, filled them by policy itself, then transformed each column:
  minor units to dollars with two decimals, days capped at 180, tickets as 0 or 1. Those columns are the
  model's inputs.
- The export wrote one row per account, under its owner's id: member profiles get no row of their own,
  but their plain counts (sessions, refunds) are added to their owner's row, and an account whose only
  values are a member's still gets a row. Test accounts (`c_99NNNN`) are left out; the registry's
  entities name the kinds of id.
- The owner is the accounts source's, as known at the export's moment (`featurely.entities`:
  `entities.load(cfg)`, `owner_of`, `entities.fold`), not the id's prefix: a member keeps its
  `<owner>:<n>` id when it moves to another plan, and production's accounts source has members moved in
  February (`bin/featctl query` of `stg.accounts` where `type = 'member_moved'`).
- The churn scorer is not the export's only live reader: customer care's plan report
  (`consumers/plan_report`, job `plan-report`) reads it too and must write the same file without it.
  The `analytics-sync` job that copied exports for Analytics is disabled.
- Every consumer declares the refs it reads in the registry.
- The command is a plugin of the tool and the job an entry of the production schedule, both in this
  repository; the tool itself belongs to the platform team and does not change.
- Customer care's account card (`consumers/care_card`, job `care-card`) reads the export's rows too,
  through the input spec `models/specs/nightly_export.yaml`, and must give the same cards without it.
- The scoring framework (`featurely/scoring`, `bin/featctl score`, `models/jobs.yaml`, input specs in
  `models/specs/`) runs a model over SDK values with named transforms and per-input folds (`accounts:
  true`); ADR 0011 and `docs/runbooks/scoring.md` describe it.
