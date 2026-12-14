# Runbook: a group keeps rebalancing

A consumer group rebalances when a member joins, leaves, or is presumed dead. Our runner uses
eager assignment (ADR 0002): on every rebalance every member gives up every partition, each
worker finishes the record it is on (or is cancelled after ten seconds), marked offsets are
committed, and the group re-forms. One rebalance costs a few seconds; one every minute stops a
group most of the time. Background: docs/postmortems/2026-06-23-rebalance-storm.md.

## The timeouts

| Setting | Value | What happens when it runs out |
|---|---|---|
| session timeout | 20 s | the broker has had no heartbeat from a member: it removes it, and the group rebalances |
| rebalance timeout | 60 s | a member did not rejoin in time after a rebalance began: it is removed |
| revoke grace | 10 s | a worker still on its record when partitions are revoked is cancelled; its record is delivered again later |
| commit interval | 1 s | marked offsets are committed this often, and on every revoke |

They are the runner's (`pkg/consume`, `Config` and the client options it sets) and the same for
every consumer.

## Recognising it

- `bin/streamctl groups describe <group>` a few times in a row: the member list (each member's id,
  client and host) keeps changing, and the state is `PreparingRebalance` or `CompletingRebalance`
  more often than `Stable`. `groups report` shows which member holds each partition.
- `bin/streamctl lag <group> --watch 30s`: the group reads far slower than its topics grow, and
  partitions show as not moving although no handler error is logged.
- The service's log has `partitions revoked` and `partitions assigned` lines every few seconds to
  a minute, and perhaps `partitions lost` (a session that expired).
- No consumer alert has to fire: a storm need not retry anything or grow lag past a threshold.

## Causes, most likely first

1. **A member that should not be there.** A process started by hand, from a workstation or in a
   shell without a sandbox's settings, joins the production group (ADR 0014, ADR 0028 point 4).
   `groups describe` shows a host or a member count that `streamctl status` does not explain.
   Every one of our clients is named `kgo`; tell processes apart by host, and by the member ids
   `groups report` shows per partition.
2. **Two copies of a service on one host.** A second `streamctl up` in another checkout of the
   repository, or a process left from an earlier `up` whose pid file is gone: `bin/streamctl doctor
   --only processes` lists what `up` started and processes running for services the repository
   no longer has; `pgrep -a sy-` shows the rest.
3. **A member that misses its heartbeats.** A host under memory pressure, a paused VM, a laptop on a
   flaky network: its session expires every so often and it rejoins.
4. **A handler slower than the revoke grace.** Every rebalance cancels the slow record and the
   next delivery starts it again; with a member joining and leaving, the same record is cut off
   each time, and the partition's committed offset in `groups report` stays where it was across
   many `partitions assigned` lines.

## What to do

1. Find the extra member and stop it at its source (its owner stops it; on our hosts,
   `bin/streamctl down` or the process itself). Do not delete the group or move its offsets: the
   group's commits are correct, and the deployed member catches up on its own.
2. If the deployed service itself flaps, look at its host (memory, CPU steal, network) before its
   code.
3. Watch it settle: `bin/streamctl lag <group> --wait 15m`, then the group's `verify-sink` spec over
   the period if it has one (`bin/streamctl verify-sink <spec> --from <start> --to <end>`).
   Rebalances redeliver records since the last commit, and sinks land them once (ADR 0002); a
   difference afterwards is a sink bug, not a rebalance effect.

A single rebalance on each `up` or `down` of a service with replicas is normal; an `Empty` group
with lag is consumer-lag.md.
