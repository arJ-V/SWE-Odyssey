# ADR 0015: Fault points and the failover drill

Status: accepted (2024-09)

The bridge's crash behaviour is part of its contract (ADR 0003), so it is tested where it matters:
`CDC_FAULT_POINT=<point>[:n]` kills the process, as `kill -9` would, the nth time a batch reaches
the point:

| Point | Where |
|---|---|
| `after-receive` | the batch's transactions are received, nothing applied |
| `after-apply` | applied in the open warehouse transaction, not committed |
| `after-commit` | committed in the warehouse, not confirmed to the source |
| `after-confirm` | confirmed |

`cdcctl simulate-failover --at <point>` runs the bridge with a fault point and restarts it. The
quarterly failover drill runs it against production (runbook `failover-drill.md`).
