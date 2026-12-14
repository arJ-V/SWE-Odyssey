# Runbook: a new consumer

1. The topic: declared in `topics/topics.yaml`. Another team's topic is `managed: false` with its
   owner (ADR 0008), read through a reader schema in `schemas/consumers/` and `schemas/gen.yaml`.
   Look at what is really on it first: `bin/streamctl schemas show <subject> --versions`,
   `bin/streamctl inspect <topic> --scan`, `--decode`.
2. The service: `cmd/<name>/main.go` on `procs.Main`, its sink in `internal/<name>`, on
   `consume.Run` (idempotent sink) or `consume.RunTx` (anything that adds up), a compacted topic
   through `consume.Bootstrap`.
3. Its entry in `deploy/services.yaml` (group, topics, `dlq: true` if it dead-letters) and its
   dead-letter topic in `deploy/dlq.yaml`.
4. The table: a migration. A `verify-sink` spec and a projector. An API resource if people read it.
5. A new group starts at the beginning of its topics unless told otherwise.
6. Test with `consumetest`, then in a sandbox.
