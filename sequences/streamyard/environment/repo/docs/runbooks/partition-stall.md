# Runbook: one partition does not move

Alert `ConsumerRetrying`: a consumer has retried the same record for ten minutes.

The runner (ADR 0002) retries a handler error with backoff for as long as it takes, and holds that
partition while it does; the other partitions go on.

1. `bin/streamctl groups lag <group>`: the stuck partition and its committed offset.
2. The consumer's log names the record and the error at every attempt:
   `handler failed; retrying ... "partition":N,"offset":O,"err":"..."`.
3. Look at the record: `bin/streamctl inspect <topic> --partition N --from-group <group> --count 1
   --decode`. `--decode` shows it with its writer schema and what our reader makes of it.
4. Decide whether the failure is transient (a database or broker outage: it will pass) or
   permanent (the record will never be landed as it is). A permanent failure is the consumer's to
   handle in code: it goes to the group's dead letters (ADR 0003), never silently skipped.
5. Never move the group's offsets past a record by hand to unblock it (ADR 0014).
