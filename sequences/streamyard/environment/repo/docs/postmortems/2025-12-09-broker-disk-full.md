# Postmortem: a broker ran short of disk and refused writes (2025-12-09)

**Impact.** For 52 minutes in the evening the cluster refused writes. Checkout and payments held
their events in their own retry queues and delivered them once writes resumed, so for those 52
minutes nothing new reached our topics and the dashboards stood still. Our consumers' offset
commits failed for the same time and were repeated afterwards. Nothing was lost; nothing was
landed twice; the dashboards were current again about twenty minutes after the end.

**Background.** A support case with the broker's vendor the week before had raised one node's log
level to trace, to capture a rare leadership problem. The setting was never put back. The node's
own logs share the data volume with its partitions.

**What happened.**
- 18:31 The volume's free space fell below the broker's configured floor. Redpanda stops accepting
  writes below the floor rather than fill the disk: produce requests and offset commits failed with
  a storage error.
- 18:33 Our consumers' periodic commits began to fail. The client retries those without a log
  line of ours, and the sinks had nothing to land (no producer could write), so no lag grew, no
  log said anything, and no alert of ours fired.
- 18:40 Checkout's on call asked in #streaming-oncall whether "our" cluster was down.
- 18:52 The platform team found the volume, rotated and removed the trace logs, and put the log
  level back.
- 19:23 Free space was back above the floor; writes resumed. Checkout's queues drained in eleven
  minutes, our consumers caught up behind them.

**What went well.**
- The floor did its job: the broker refused writes before the disk was full, so no segment was
  left half written and nothing needed repair.
- Commit after write (ADR 0002) meant the failed commits cost nothing: after a commit fails, the
  records since the last good one are delivered again and the idempotent sinks land them once.

**What went badly.**
- We heard about it from another team. Our alerts are about our processes falling behind, and with
  nothing produced, nothing fell behind.
- Nobody on our side could see the broker's free space, or say quickly which of our topics were
  large. We read our topics' sizes from the admin API only after the platform team asked.

**What we changed.**
- The platform alerts on every broker's free space against its floor, and a raised log level
  expires after a day.
- docs/runbooks/broker-disk.md: how to recognise refused writes from our side, and what is ours to
  look at (our topics' sizes and cleanup settings) and what is the platform's.
- `streamctl topics show` reports each partition's size on disk and the topic's cleanup settings
  in words, so "which of ours is big, and why" is one command.
- Retention and segment settings of our topics change only through `topic.config` steps (ADR
  0005), so every size question has a reviewed answer in `topics/topics.yaml` and the ledger.
