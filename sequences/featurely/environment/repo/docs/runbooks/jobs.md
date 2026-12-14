# Runbook: the nightly jobs

The production jobs are `deploy/schedule.yaml` (`bin/featctl schedule list`); every one is a featctl
command, run on the batch hosts as the store's user. The table of jobs is in
[../reference/commands.md](../reference/commands.md#production-jobs). This page
is how the night fits together and what to do when part of it fails.

## The shape of a night (UTC)

```
00:10  offline-nightly    ingest, compute each batch version's run at today's 00:00Z cutoff
00:35  online-daily       load each version's run in force into the online store
00:40  csv-export         the nightly export (ADR 0008), then the jobs that read it:
01:00    churn-score        Growth's churn scores
01:05    plan-report        customer care's refund report
01:20    care-card          customer care's account cards
01:10  basket-score       scoring jobs that read the online store through the SDK
01:15  refund-watch
02:00  contracts-nightly  yesterday's landed batches against their contracts
03:05  online-late        load again: versions whose run is served later in the night (their lag)
03:30  monitor-nightly    the monitor's checks and rules, saved
06:00  parity-nightly     serving against training
 all   stream             the streaming consumer, continuous
 all   ops-board          the board's service, continuous
```

`after:` makes a job wait for another to finish. A job whose `after` failed does not run: the
scheduler marks it skipped and the job's owner gets the failure of the job it waited for, not its
own.

Only `offline-nightly` writes the offline store. Everything else reads it read-only or not at all,
so a job that runs while the offline job holds the store fails with DuckDB's lock error (the message
names the holder's PID); the schedule keeps readers after it for that reason.

## Did the night go well?

```
bin/featctl query "SELECT ref, max(as_of), max(computed_at) FROM meta.runs GROUP BY ref ORDER BY ref"
bin/featctl monitor last                     # the monitor's last saved run: alerts, if any
ls $FEATURELY_HOME/scores/*/ $FEATURELY_HOME/reports/*/ | tail
```

- Every batch version has a run at today's 00:00Z cutoff, computed after 00:10Z.
- `monitor last` shows no `page` alerts; `ticket` alerts are in the owners' queues already.
- Each consumer's file for today exists. Scoring jobs' manifests (`<file>.manifest.json`) have a
  `rows` count near yesterday's (`bin/featctl score show JOB --date D`).
- `parity-nightly` printed `parity: N ref(s), 0 mismatched value(s)`.

## When a job fails

| Job | First steps |
|---|---|
| `offline-nightly` | Read its log. A lock error: find the PID's owner and have them close it, then rerun. A SQL error in one version: the other versions' runs were computed; fix forward (a new version or an amendment, [fix-a-published-feature.md](fix-a-published-feature.md)) |
| `online-daily`, `online-late` | `REFUSE H2-published`: see on-call.md. A key-format message: the online store was not migrated; `bin/featctl deploy --component online --component stream` is a platform decision, not an on-call one |
| `csv-export` | The export reads the online store as it is when it runs: rerun after `online-daily` succeeded, then its readers ([csv-export.md](csv-export.md)) |
| a consumer (`churn-score`, `plan-report`, `care-card`) | `no export for <day>`: the export did not run for that day; rerun it first. Anything else is the consumer owner's (CODEOWNERS) |
| a scoring job | `bin/featctl score check`; then `score run JOB --date D --out /tmp/x.jsonl` to see the error without touching the night's file ([scoring.md](scoring.md)) |
| `contracts-nightly` | Its report is mailed whatever it finds; a failure to run is usually a contract file that does not load (`bin/featctl contracts show SOURCE`) |
| `monitor-nightly` | Exit 3: a check could not run; the others did. `bin/featctl monitor run --check NAME` shows the error ([monitoring.md](monitoring.md)) |
| `parity-nightly` | A `MISMATCH`: on-call.md's row. Not a job failure: parity found something |
| `stream` | It must always run. See [streaming.md](streaming.md) and on-call.md, "Zone counters stop moving" |

## Rerunning a night

Every job is safe to run again: a run is a function of its cutoff and what had landed before it
(ADR 0002), the online load writes the run in force, and each consumer rewrites its day's file.
Rerun in the schedule's order, from the first job that failed, for the same `{date}`:

```
bin/featctl materialize --offline                          # computes only the runs that are missing
bin/featctl materialize --online
bin/featctl export-csv --date 2026-01-14
bin/featctl run churn_scorer --date 2026-01-14
bin/featctl run plan_report --date 2026-01-14
bin/featctl score run basket-propensity --date 2026-01-14
bin/featctl score run refund-watch --date 2026-01-14
bin/featctl run care_card --date 2026-01-14
```

Readers of the online store (the export, the scoring jobs) read it as it is *now*, not as it was at
01:00Z. Rerunning yesterday's date this afternoon gives this afternoon's values under yesterday's
file name. If a team needs the night as it should have been, say so in the job's channel rather than
overwrite a file someone has already used; `score diff` shows what moved.

## Changing the schedule

A change to `deploy/schedule.yaml` is reviewed by the platform team and the owners of the jobs it
moves. Keep a reader after its writer (`after:`), keep anything that opens the offline store
read-write out of 00:10-00:35Z, and say in the change which teams' mornings it moves.
