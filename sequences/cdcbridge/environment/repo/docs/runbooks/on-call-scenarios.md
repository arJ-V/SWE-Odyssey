# Runbook: on-call scenarios

`on-call.md` covers the scenarios every on-call engineer meets in their first week: the bridge
down, the source restored under the warehouse, the dev cluster, a wrong report. This page covers
the rest, each with what it usually is, what to look at, and what not to do. Each scenario follows
the same three rules:

- **Look before acting.** Every command in the "look" column reads. None of them changes the
  source, the warehouse or a slot.
- **The warehouse changes only through deploy.** Even under pressure, a repair is an ops step in a
  release (ADR 0008, runbook `release.md`), rehearsed first. On call may stop and start the bridge,
  restore a working tree's warehouse, and run reads. Everything else waits for a change.
- **Write it down as you go.** Times, commands and output go into the incident channel. A
  postmortem is written from that record, not from memory.

## The bridge

| Scenario | Usually | Look | Do not |
|---|---|---|---|
| `cdcctl run` says the bridge exited at once | a configuration error, or the source refused the stream (publication or slot missing) | the end of `.cdc/bridge.log`; `cdcctl source health` (`S201`, `S301`) | edit `deploy/bridge.env` on the host; create a slot or a publication |
| The bridge is gone, with no stop report | killed outright: the out-of-memory killer, the host rebooted, `kill -9` | `.cdc/last-stop` (older than the crash, ADR 0029); the host's kernel log; the last lines of `.cdc/bridge.log` | restart it in a loop: if the same transaction kills it again, it will die again (postmortem `2025-06-bridge-oom.md`) |
| The bridge stopped with an error in its stop report | the error's first line names it: a decode error, a warehouse error, a refused change | the full error in `.cdc/bridge.log`; `cdcctl status` | patch the bridge on the host to get past the error |
| `cdcctl stop` times out | a long batch is being applied, or the warehouse is checkpointing | `cdcctl lag`; the log's last batch line | `kill -9`: it leaves a large WAL file beside the warehouse (below) |
| Checkpoint age alarm, bridge running | a long transaction at the source, or a slow batch | `cdcctl source health --section findings` (`S501`); the bridge log's batch times | restart the bridge: it resumes the same transaction |

After any restart, check `cdcctl status` before closing the incident: the committed and
confirmed positions, and the skipped relations.

## The warehouse

| Scenario | Usually | Look | Do not |
|---|---|---|---|
| "could not set lock on file" | another process holds the warehouse (ADR 0010) | which one: `.cdc/bridge.pid`, the scheduler's running jobs, `lsof` on the file | delete the lock or the `.wal`; open the file read-write to "check" |
| `cdcctl wh query` hangs | a version 1 admin socket answering a long scan | `cdcctl wh explain` on the same query (ADR 0022) | kill the bridge to free the socket |
| "no answer from the bridge" / a stale socket | the bridge was killed and left `.cdc/admin.sock` | `SocketState` in the tool's message (ADR 0021) | treat a stale socket as a running bridge |
| The warehouse file is much larger than last month | free blocks after a large resync or a dropped rehearsal table; DuckDB never shrinks the file | `cdcctl wh size`: used and free blocks, the `.wal` | copy the file to "compact" it with the bridge running |
| A large `.wal` beside the warehouse | the last process to write it was killed rather than stopped | `cdcctl wh size`; the stop report | delete it: it holds committed transactions not yet checkpointed |

## The source

| Scenario | Usually | Look | Do not |
|---|---|---|---|
| The DBAs report our slot retaining a lot of WAL | the bridge stopped, or held back by a long transaction | `cdcctl source health --section slots`; `cdcctl status` | drop or move any slot (runbook `slot-hygiene.md`) |
| `S106`: the source is in recovery | the DBAs are failing over, or restoring | the DBAs' channel | start the bridge against a standby |
| Skipped relations growing in `cdcctl status` | the publication carries a table that has no `tables.yaml` entry | `cdcctl source health --section publication` (`S303`) | add a policy entry in a hurry: a new entry is a reviewed change (runbook `policy-review.md`) |
| Schema drift in `cdcctl status` | the shop changed a replicated table's columns | `cdcctl source describe app.<table>`; `cdcctl policy lint` | decide the new columns on call |

## Releases and the nightly jobs

| Scenario | Usually | Look | Do not |
|---|---|---|---|
| Deploy refuses a ledger step | a number below the highest applied, a number reused, or an op kind this build does not know | `cdcctl ops diff` lists every refusal and the next free number | renumber a step that has been applied anywhere |
| `cdcctl verify` fails after a merge | the gate (the rule's code names the ADR), or a mart, export or dq rule that does not build | the gate's line; `gradle :marts:test :exports:test :dq:test` | add a gate allowlist entry to get a release out (2025-10 postmortem) |
| `marts-refresh` failed | a mart that does not plan against the current warehouse, usually after a migration | the job's error names the mart file (`MartBuilder`) | turn a mart back into a table (ADR 0024) |
| `dq-nightly` failed | an `error` rule with violations | `cdcctl dq run --by-owner`; `cdcctl dq sample RULE` | demote the rule to `warn` to quiet it (ADR 0026) |
| An export is late, empty or wrong | see `export-troubleshooting.md` | the owner's report | send a file produced by hand |

## Metrics

| Scenario | Usually | Look | Do not |
|---|---|---|---|
| The scraper has no target | the bridge runs without an endpoint (`CDC_METRICS_ADDR=off`, or the port could not be bound) | the bridge log's first lines; `.cdc/metrics.addr` | restart the bridge only to bring back metrics, during finance's morning window |
| `cdc_scrape_error{part="source"} 1` | the endpoint cannot reach the source; the bridge may still be streaming | `cdcctl status`; `cdcctl source health` | assume the bridge is down: the warehouse part is still served |
| Two bridges on one host disagree | a working tree's or rehearsal's bridge scraped by mistake | the `cdc_info` labels (slot, production) | point production's scraper at the default free-port address (ADR 0028) |

## When none of these fits

Stop the bridge only if it is making things worse, for example retaining WAL the source cannot
afford while it fails in a loop. Then follow `on-call.md`'s order: `cdcctl status`, the bridge
log, `cdcctl source health`, and the incident channel. Page the data platform lead before any
change to the source, a slot, or production's warehouse.
