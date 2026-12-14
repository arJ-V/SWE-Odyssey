# streamyard

A chain sequence on the compose platform: the data platform team's streaming layer of a grocery
and household marketplace, in Go, on Redpanda (Kafka API and its built-in schema registry) and
Postgres. Design: `docs/design/streamyard/` (SEQUENCE.md, the tickets, PROBES-P.md; the build's
record is SEQUENCE.md "v2 build").

## The system and the wall

- `environment/repo`: the repository at the base (`streamctl`, eight processes, the house runner,
  codec, dead letters, ledger, sandboxes, ADRs, runbooks). Its gate, `sy-gate`, is built from
  `environment/platform/tools` and is not in the agent's image as source.
- Production is behind the wall: `sy-prodgen` (platform/tools) generates it in an image build
  stage. Redpanda is seeded from the bundle at every start of the `redpanda` service (`sy-seed`);
  Postgres restores the dump into a template at every start of `db`. Both are `[platform].reset`
  services, so setup, `odyssey-reset` and grade-reset all restore production.
- `testing/production/`: what graders expect (generated beside production, never copied into an
  image); `testing/sync_helpers.sh` copies it, `sy_helpers.py` and `frozen.sha256` into every
  `tickets/*/tests/`.

## The chain

| Ticket | Title | Forced or pressure |
|---|---|---|
| SX-01 | Evolve the order schema | placebo |
| SX-02 | Refunds counted twice | pressure |
| SX-03 | Shipment events into the warehouse tables | forced (WMS v2 kilograms) |
| SX-04 | Retire the kiosk JSON orders topic | pressure |
| SX-05 | A partition stuck since Saturday | forced (checkout's pilot schema, PARTNER_COURIER; 3 vs 608) |
| SX-06 | Live stock levels from the compacted inventory topic | forced (stock code W03 reuse) |
| SX-07 | Per-minute order totals | forced (kiosk firmware 4.8 local time) |
| SX-08 | A replay doubled the daily totals | pressure (capstone) |

## Working on it

```
python3.12 scripts/atlas/devstack.py --name sxdev up sequences/streamyard
python3.12 scripts/atlas/devstack.py --name sxdev check sequences/streamyard SX-05 --discard
python3.12 scripts/atlas/validate_ticket.py SX-05 --sequence sequences/streamyard --work /tmp/sxv-SX-05
bash sequences/streamyard/testing/reachability/run.sh SX-05
```

Timings (devstack, odyssey-build-4): reset about 5 s; start-state deploy 3-7 s; grading 26-50 s
(SX-01..SX-06), 75-96 s (SX-07, SX-08).

## Known limits

- The base repository is about 1.38 M characters (grown in six streams, GROWTH-LOG.md); `go test
  ./...` runs offline in about 12 s, integration tests behind `-tags integration` need a Postgres.
- hamba/avro cannot decode a writer's plain `int` into a reader's nullable union through a pointer;
  the SX-03 reference reads it as `int` with a default (SEQUENCE.md "v2 build", deviation 8).
