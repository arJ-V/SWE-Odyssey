# Local development

Your workstation has the toolchain (Rust 1.88 through rustup, the musl target, vendored
dependencies, no network needed), Postgres (`db`, reachable with your PG* settings as the
`builder` role) and the released `gatectl`. The database starts as a copy of production (tenants,
credentials, settings, policy history, access records); `tools/dev_seed.sh` adds two throwaway
tenants if you want some of your own.

```
bin/gatectl deploy --all          # migrations, seeds, config, policies, then cargo build
bin/gatectl up                    # the gateway (:8080, admin :9901) and gk-devupstream (:9001-9006)
bin/gatectl up --restart          # after a build
bin/gatectl status
bin/gatectl down
```

Builds go to `$CARGO_TARGET_DIR` (`/var/cache/gatekeep/target`), as
`x86_64-unknown-linux-musl/debug/gatekeep`. After editing a crate: `cargo build -p gatekeep` (or
`bin/gatectl deploy --component build`), then `bin/gatectl up --restart`. Config and policy
changes need no restart: `bin/gatectl deploy --component config` (or `policies`) and the running
gateway rebuilds its snapshot.

Logs, process ids and the generated admin token are in `.gatekeep/` at the repository root:
`gatekeep.log` (the gateway: access lines, snapshot rebuilds, policy and limiter problems),
`gk-devupstream.log`, and `upstream-requests.jsonl` (one line per request an imitation upstream
received, as received).

## Calling it

```
TOKEN=$(bin/gatectl token mint --tenant t-birch)            # the plan's scopes, 24 h
TOKEN=$(bin/gatectl token mint --tenant t-birch --scopes orders:read --ttl 600)
curl -s -H "Authorization: Bearer $TOKEN" localhost:8080/t/t-birch/orders/1
bin/gatectl token inspect "$TOKEN"
bin/gatectl clock show; bin/gatectl clock advance 90s     # business time (ADR 0007)
bin/gatectl audit tail --tenant t-birch -n 5
curl -s -H "X-GK-Admin-Token: $(cat .gatekeep/admin-token)" localhost:9901/admin/snapshot
```

gk-devupstream echoes what it received (`target`, `resolved`, the `X-GK-*` headers). Query
switches make it misbehave on purpose: `gk_status=503`, `gk_delay_ms=3000`, `gk_stream_kb=500`,
`gk_hold=<tag>` and `gk_hold_body=<tag>` (released with
`curl -X POST 'localhost:9009/release?tag=<tag>'`).

## Starting over

`odyssey-reset` (as root) puts the workstation's database back to production as it was when your
session started: everything you deployed, pushed or wrote in it is gone, and your PG* identity is
renewed. Nothing is redeployed; run `bin/gatectl deploy --all` after it. Your working tree and
running processes are untouched (restart the gateway: `bin/gatectl up --restart`).

## Rehearsing on a copy of production

```
bin/gatectl deploy --rehearse      # copy production into gatekeep_rehearse, deploy this tree there,
                                   # build, and start a gateway on it cold (proxy :8180, admin :10001)
bin/gatectl up --db gatekeep_rehearse --port-offset 100     # attach to it again later
bin/gatectl down --port-offset 100
```

The rehearsal gateway shares the dev upstreams; `PGDATABASE=gatekeep_rehearse bin/gatectl ...`
points any other command at the copy.

## Checks

```
bin/gatectl verify                 # the gate (every rule; ADRs name them)
bin/gatectl audit-routes
bin/gatectl check-policy
bin/gatectl matrix-test --matrix policies/matrix.toml
cargo test -p gk-core -p gk-policy -p gk-limits
```
