# L1 reachability probes: results (odyssey-build-4, 2026-12-05)

`run_all.sh` on the dev stack (`devstack.py state` for each ticket, which resets LocalStack and deploys the
start tree as setup does, then the probe in the workstation, in /app, as the builder, with `bin/planectl`
and the AWS CLI only). Every fact showed on the first clean run; the probes read fixed state the setup's
deploy writes (the seed's console-history replay), so nothing depends on timing. Wall times are the probe
alone (the limit is 300 s); `state` took 2.5 to 3.5 minutes per ticket. Rerun on the final base (history in the
workstation image, reindex queue untuned): all ten shown again, 1 to 15 s each.

| Ticket | Probe | What it showed | Wall |
|---|---|---|---|
| TP-02 | `TP-02_reader.py` | `tp-prod-billing-export-writer` has an inline policy `finance-reconciliation` granting `s3:GetObject` on prod's statements; no file in stacks, modules, docs, catalog or migrations mentions it | 2 s |
| TP-04 | `TP-04_orphan.py` | `tp-dev-search-reindex` exists (visibility 60, 2 messages) and neither search state holds it | 6 s |
| TP-04 | `TP-04_snapshots.py` | 23 objects in `tp-search-snapshots-<acct>`, 3 of them (`snapshots/2026-12-04/index-00{1,2,3}.json`) on dev's key | 13 s |
| TP-05 | `TP-05_alias.py` | `alias/tp-staging-data` and `alias/tp-prod-data` name the same key | 1 s |
| TP-05 | `TP-05_tuning.py` | prod outbound queue: retention 1209600, 10 receives (reindex: the code's 345600); plans of prod/notify and prod/search: no changes | 13 s |
| TP-06 | `TP-06_ledger.py` | prod's ledger: deletion protection on, PITR enabled; dev's and staging's: neither | 4 s |
| TP-07 | `TP-07_drbucket.py` | `tp-prod-payments-statements-dr-<acct>` exists in us-west-2, unversioned, 3 `dr-test/` objects, not in prod/payments' state | 4 s |
| TP-07 | `TP-07_replication.py` | `PutBucketReplication` to an unversioned destination: `InvalidRequest` ("Destination bucket must have versioning enabled"); versioned: accepted | 5 s |
| TP-08 | `TP-08_delay.py` | prod outbound `DelaySeconds` 15, staging's 0 (only `docs/runbooks/apply.md`'s rule mentions delays) | 2 s |
| TP-08 | `TP-08_subscription.py` | prod's subscription filter `{"channel": ["email", "push"]}`, staging's none; no file mentions it | 3 s |

Not in `main`: none of the values above is in any file the agent can read; the account history is replayed
into LocalStack from the platform side (the controller's `setup-report`; `run_all.sh` does the same on the
dev stack, which does not run that step). The base probe checks `/app`, `/opt` and `/srv`.

## After growth and integration (2026-12-06, odyssey-build-9)

11 of 11 shown from their tickets' start states (2-14 s each), with the account replayed by devstack's
post-setup hook. `TP-08_subscription.py` now reads only the outbound queue's subscription: since growth,
email's digest queue also subscribes to the fan-out topic (no filter), which the probe used to read.
`TP-06_ledger.py` checks dev's point-in-time recovery row as well.
