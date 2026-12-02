# fleetpulse build notes (running)

## Status
- Phase 1 (platform probes): done, see testing/fact_probes/RESULTS.md. P1 needs the fallback (drill proxy).
- Phase 2 (base repo): IN PROGRESS.
- Phase 3 tickets: none yet (FP-01 is a stub so devstack loads).

## Decisions (also go to README.md at the end)
- P1 fallback: `fp-stream-drill` Lambda behind REST API `StreamDrillAPI`; fp-ingest's kinesis client points at it
  (env STREAM_ENDPOINT_URL). Fault share in SSM `/fleetpulse/drill/stream` = {"fail_pct": N, "until": epoch}.
- Firehose on this image: no buffering delay, key = <Prefix>YYYY/MM/DD/HH/<stream>-<time>-<uuid> by delivery time,
  prefix expressions not evaluated. So "event-date prefix" (FP-04) = archiver writes readings of another date
  straight to S3 under raw/<reading date>/; same-date readings keep going through Firehose.
- Alarm periods are 10 s (AWS-valid high-resolution), not minutes: LocalStack evaluates every
  EvaluationPeriods*Period seconds over EvaluationPeriods+2 periods. "minutes" in the design -> 10-second periods.
- Alarm notifications: SNS fp-alerts -> SQS fp-alert-events -> fp-incident (bounded concurrency; 240 alarms notify
  at deploy and direct SNS->Lambda started 12 containers).
- Device registry: DynamoDB `devices` (not protected). Graders register fresh devices with the verifier key.
- Tools that change data call functions (fp-seeder, fp-recompute, fp-archive-repair); graders invoke those.
- Lambdas carry no YAML parser: each service has metrics_table.py; gate H1 compares them with contracts/metrics.yaml.
- Alert rule schema is data (alerts/_schema.yaml) so tickets extend it without editing gate code.
- Second base rule on signal_dbm (`signal-floor`) so FP-07 has alarms that only pruning removes.
- late-window test (FP-04): grader raises /fleetpulse/settings/late_window_sec and bumps config_version, then
  invokes fp-rollup itself (no waiting on the schedule).
- FP-05 recompile check: grader runs `deploy.py --component alerts` as nobody with the BUILDER key on a repo copy.

## Next
- write base repo, deploy, verify, seed timing; then FP-01.
