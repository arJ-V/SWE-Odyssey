# Upgrading the platform underneath

relaybox's own releases are `relayctl deploy` (docs/runbooks/release.md). This page is about what it
runs on.

## Postgres

- Minor versions: rolling, one replica at a time, then a failover. relaybox reconnects; the dispatcher
  pauses itself for the seconds the primary is unavailable (its claims fail and are retried).
- Major versions: a new cluster with logical replication, then a cut-over in a pause window
  (`relayctl dispatch pause "postgres upgrade"`), then `resume`. Rehearse on staging first, including
  `relayctl deploy --rehearse HEAD` against the new version.
- After either: `relayctl verify` and `go test ./...` with `RELAY_TEST_DATABASE_URL` pointing at the
  new version.

## NATS

- Rolling restarts of a cluster lose nothing: publishes are retried, jobs are redelivered after
  `RELAY_ACK_WAIT`.
- After an upgrade, `relayctl nats streams` should list every stream of `deploy/nats/streams.yaml`
  with the settings the lock records.

## Go

The toolchain is pinned in the image (Go 1.22) and in `go.mod`. A Go upgrade is a release like any
other: change the image and `go.mod`, run the gate and the tests, rehearse. The module cache is baked
into the image, so builds never reach the network.

## The image's other tools

Python (the graders' and the Python SDK's tests) and Node (the TypeScript SDK's tests) are pinned in
the image too. `relayctl verify` runs both SDK suites; an upgrade that breaks one shows there first.
