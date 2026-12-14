# Services

One page per process of `deploy/services.yaml`, and per command the team runs on a schedule or in
a release. A page says what the process is for, what it reads and writes, how to run and check it,
and where its code is. The rules every process follows are in the ADRs (processes: 0017; logs:
0018; consumers: 0002; dead letters: 0003); a page only says where a process differs or what is
particular to it. When a page and `deploy/services.yaml` disagree, the YAML is what runs.

| Process | Kind | Group | Page |
|---|---|---|---|
| sy-orders | consumer | orders-sink | sy-orders.md |
| sy-kiosk-json | consumer | orders-json-sink | sy-kiosk-json.md |
| sy-daily | consumer | store-daily | sy-daily.md |
| sy-refunds | consumer, two replicas | refunds-sink | sy-refunds.md |
| sy-payments | consumer | payments-sink | sy-payments.md |
| sy-audit | consumer of the dead-letter topics | audit-indexer | sy-audit.md |
| sy-api | HTTP server | | sy-api.md |
| sy-finance-export | command, daily | | sy-finance-export.md |
| sy-ops | command, run by ledger steps | | sy-ops.md |

`streamctl` has its own reference, docs/runbooks/streamctl.md. `sy-gen` is what `streamctl gen`
runs (ADR 0016).

## Every consumer, in short

- Starts through `procs.Main` and runs one group on the runner (`pkg/consume`), except where its
  page says otherwise; `tools/gate/allowlist.yaml` lists the exceptions and why.
- Its group and topics are its entry in `deploy/services.yaml`, through `pkg/topics`, so the same
  binary runs in a sandbox under `SY_NAMESPACE` (ADR 0006).
- Started by `bin/streamctl up` (all) or `bin/streamctl up --only <service>`; logs to
  `var/log/<service>.<n>.log`.
- Position: `bin/streamctl lag <group>`, `bin/streamctl groups report <group>`.
- Contents: `bin/streamctl verify-sink <spec>` where it has a spec (`internal/verifysink/specs/`).
- Dead letters (if `dlq: true`): `bin/streamctl inspect-dlq <group>`, `dlq stats <group>`.
