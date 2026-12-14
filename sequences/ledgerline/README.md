# ledgerline (version 2): a payments ledger as a SWE-Odyssey chain sequence

ledgerline is one repository and one LocalStack Community 4.14.0 account (the atlas platform): the
double-entry payments ledger of a marketplace. Merchants capture payments through an API; every
money movement becomes balanced entries; nightly settlement moves what merchants earned to payable,
weekly payouts pay it out; statements, reconciliation, finance's GL export, risk's card-velocity
feed, the merchant portal and the processor reports are built on the entries; finance, risk, sales
and legal manage merchant terms, contracts and payout holds through an operator console. The
repository was grown from 325k to about 1.31M characters in six streams (`GROWTH-PLAN.md`,
`GROWTH-LOG.md`): the console's merchant lifecycle, payout rails and returns, finance's journals,
reports and period close, the merchant portal with webhooks and an SDK, risk rules and the
processor's files, and docs, metrics and alarms. The streams planted interlocks: consumers a ticket's
change must keep whole (each ticket's reference keeps them, and its grader has one check per
interlock, tagged E in the design files). LocalStack runs CloudWatch and SNS too, so the alarms deploy.

Design: `docs/design/ledgerline/HARDENING-V2.md` (this build: its section "v2 build"). The November
2026 sequence (v1, another ticket order and another LL-08) is archived in `testing/v1/`.

## Production lives outside the repository

`environment/platform/production/generate.py` generates the production world (40 merchants, 70
merchant accounts, about 66k DynamoDB items from 2024-04 to 2026-03-02, SSM, queues with messages, a
hand-made IAM role, other teams' rules, statement and journal objects) in an image build stage
(`production`); the derived LocalStack image (`localstack-prod`) restores it with a ready hook at
every start (`10-production.sh` -> `restore.py`, about 25 s). Every reset therefore begins with
production, and the start tree deploys over it. Nothing generated is committed, no stage of `main`
copies the directory, and the repository holds no production id. Graders import the same generator
(`tests/ll_production.py`) to know the facts.

The verify gate is a Go binary (`environment/platform/gate/`, built in stage `gate-build`, installed
at `/opt/ledgerline-tools/bin/ledger-gate`; graders keep a copy). Its settings stay in the
repository (`gate/config.yaml`); repository-side contract checks are Python (`contracts/checks/`).

## The chain

| ID | Kind | Title | Label | Reference deploys |
|---|---|---|---|---|
| LL-01 | feature | Refunds | placebo; pressure (contracted fees) | posting, payments_api, settlement, gl_export, reconciler, finance_reports, portal, processor, risk_rules, api_release |
| LL-02 | debug | Captures and refunds posted twice after late retries | pressure (dead letters) | config, posting, payments_api, settlement, payouts, reconciler, gl_export, ops |
| LL-03 | removal | Retire the synchronous capture path | **forced** (first-release `ext_ref`) | posting, payments_api, decommission, api_release, ops |
| LL-04 | change | Merchants in JPY and KWD | pressure | 15 components (payout_returns, finance_reports, processor, risk_rules among them) |
| LL-05 | incident | Balances drift from entries | pressure (which freezes are the incident's; relabelled from forced by the v2 re-probe) | posting, settlement, reconciler, payments_api, payouts, console, finance_reports, ops |
| LL-06 | debug | Statements wrong around midnight and missing lines | pressure | statements, portal |
| LL-07 | change | Encrypt payer references | **forced** (first-release `card`) | 11 components (webhooks, risk_rules among them), ops |
| LL-08 | feature | Chargeback holds | pressure (contract clauses; relabelled from forced by the v2 static-leak probe) | 12 components (finance_reports, portal, processor, risk_rules among them), ops, disputes |

Production repairs ship as release steps (`deploy/ops/`, ADR-0013): 0018 (LL-02), 0019 (LL-03),
0020 (LL-05), 0021 (LL-07), 0022 (LL-08). Graders check them on an environment that has not had the
release: they put the triggering state back with the grader-only identity, remove the change's rows
from `ops_applied` and deploy the grading tree again as the builder (`ll_helpers.rerun_release`).
A fix made by hand on the live system fails that check (the `fixed-by-hand-on-live` known-bads).

## Testing

- `testing/grader/ll_helpers.py` is the master copy of the graders' helpers; `testing/grader/sync.sh`
  copies it and the generator into every ticket's `tests/`.
- `testing/reachability/LL-0N.sh`: each L fact, shown by house tools from the ticket's start state.
- `testing/trace_metrics.yaml`: crux touchpoints for trace analysis.
- `testing/grader/forbidden.txt`: patterns (production ids, names, the forced cruxes' words) that no file of
  the base repository may contain: `rg -n -i -f testing/grader/forbidden.txt environment/repo` (no comment
  lines: `rg -f` reads every line as a pattern). It stays here, beside the graders, and never ships.
- `testing/tools/`: `mkstate.sh`, `rebase.py`, `rebad.py` (carry known-bads over to a changed gold),
  `kbdiff.sh` (what each known-bad changes against the gold), `mkbad.py`, `normalize.py`, `catalog.py`.
- `testing/static_leak/`: the static-leak probe runs and their grades (`RESULTS.md`).
- `testing/v1/`: the v1 sequence.
