# Uploads that do not progress

An upload that stays in `uploaded` was never processed by the probe.

1. `python3 tools/queues.py --peek 5` shows the depth of `ingest-queue` and `ingest-dlq` and the
   events parked in the dead-letter queue. A message goes there after three failed attempts;
   attempts are one visibility timeout (60 s) apart.
2. `aws logs tail /aws/lambda/mv-probe --since 15m` shows one line per event with its outcome,
   or the error that sent the message back.
3. `aws logs tail /aws/lambda/mv-notify --since 15m` shows whether the event was forwarded at
   all.
4. When the cause is fixed, send the event again:
   `python3 tools/replay_notification.py --asset <id>`.

`bin/mvctl show-asset --asset <id>` prints the record and the asset's executions at any point.
