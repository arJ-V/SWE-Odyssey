# Runbook: shipping a release

Decision: ADR 0009. A release is an upgrade of a running system: `relayctl deploy` runs on top of
the database and streams the previous release left, and nothing is changed by hand.

## Before merging

```sh
relayctl verify                       # the house rules
relayctl proto-lint                   # the API is still compatible; then --update to record it
relayctl gen                          # if a proto or internal/breaker/machine.yaml changed
relayctl migrate sum                  # if a migration was added
relayctl nats lock                    # if deploy/nats/streams.yaml changed
go test ./...
relayctl deploy --rehearse HEAD       # the upgrade from the last commit to your working tree
```

`--rehearse <ref>` deploys the release at `<ref>` to the scratch database (`relay_rehearse`) and NATS
account, then upgrades it to the working tree, so a migration or ops step that only works on an
empty system fails here first.

## What goes where

Migrations change the schema (db/README.md), `deploy/nats/streams.yaml` declares streams and
consumers, and `deploy/services.yaml` and `deploy/env/relay.env` say which processes run and with
what. Whatever else a release must change on the systems it reaches ships in the ops ledger
(ADR 0009). A `go` step names an op registered in `internal/ops/registry.go` (see
`internal/ops/backfill_attempt_counts.go`) and runs through `relay-ops`, built from the release.

## Deploying

```sh
relayctl deploy --all                 # schema, streams, seed, ops, build, in that order
relayctl down && relayctl up          # restart the processes on the new binaries
relayctl ops list                     # which ops steps this system has applied
```

Each ops step is applied once per system, in number order, and recorded in `ops_applied`.

## Starting over

A deploy that went wrong on your environment is undone by starting from production again, not by
repairing rows by hand:

```sh
odyssey-reset                         # database, NATS and the customers' servers back to production (~5 s)
relayctl deploy --all                 # then deploy the working tree again
relayctl up
```

`odyssey-reset` issues new service credentials, so running clients reconnect, and it leaves your
working tree alone. Rehearse first (`relayctl deploy --rehearse HEAD`) and you rarely need it.
