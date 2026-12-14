# Runbook: the cluster refuses writes, or a broker is short of disk

The brokers are the platform team's; their disks, log levels and floors are theirs to fix. Ours is
to recognise the situation quickly, say which of our topics take the space and why, and not make
it worse. Background: docs/postmortems/2025-12-09-broker-disk-full.md.

## Recognising it

- Producers fail, not consumers. Checkout or payments report that they cannot write; our tools that
  produce (`dlq redrive`, `produce` in a sandbox) fail with a storage or "not enough space" error.
- Our consumers read normally but have nothing new to land, so lag does not grow; their commits
  fail and are retried by the client without a line in our logs.
- A consumer that dead-letters a record holds that partition: the letter is refused, the runner
  retries it (ADR 0003, letters before commits), and `ConsumerRetrying` may page with
  `handler failed; retrying` lines whose `err` is the broker's storage error. That partition is not
  stuck on its record: once the broker accepts writes, the letter goes and the partition moves.
- The platform's disk alerts say which broker; the broker's admin API is the platform's, not
  reachable with our identity.

## What to do

1. Tell #streaming-oncall and the platform team which writes fail and since when. Do not restart
   our consumers: they are waiting correctly, and a restart only adds a rebalance.
2. Show which of our topics are large, so the platform team knows what is ours:

   ```
   bin/streamctl topics list
   bin/streamctl topics show <topic>          # cleanup in words; size on disk per partition
   rpk cluster logdirs describe --aggregate-into topic
   ```

   `topics show` says how long records are kept (by time and by size per partition), whether the
   topic is compacted, when segments roll, and whether a live config differs from what
   `topics/topics.yaml` declares (drift: someone changed it by hand).
3. Look for what should not be there:
   - sandbox topics (`sbxN.*`) of sandboxes nobody uses: `bin/streamctl sandbox list`, then
     `bin/streamctl sandbox drop N` once the owner agrees (ADR 0028);
   - undeclared topics with our names: `bin/streamctl doctor --only cluster` lists topics on the
     cluster the repository does not declare.
4. Do not change retention or delete records of a declared topic to free space. Retention of our
   topics is a decision recorded in `topics/topics.yaml` and changed by a `topic.config` step in a
   release (ADR 0005); several of our topics keep their full history on purpose, because replays
   and verify-sink read it (ADR 0009). If space must be freed now, the platform team decides where.
5. When writes resume: `bin/streamctl lag --watch 30s` until every group moves, then
   `bin/streamctl lag --wait 10m`. Nothing needs replaying: commits that failed are simply made
   again, and records delivered twice land once (ADR 0002).

## Afterwards

- If one of our topics grew faster than expected, open a pull request with its retention or
  segment settings in `topics/topics.yaml` and a `topic.config` step, with the sizes from step 2
  in its description.
- If the space went to sandboxes, say so in the hand-over; ADR 0028 applies.
