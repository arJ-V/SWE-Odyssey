# Runbook: streaming

The streaming consumer keeps the counters of the streaming versions current (ADR 0007).

## Running it

- `bin/featctl stream` runs until stopped, a pass over the landing area every few seconds
  (`featurely.yaml`, `stream.poll_seconds`). The `stream` job runs it on the stream host.
- `bin/featctl stream --once` applies what has landed and exits.
- `bin/featctl stream --rebuild <ref>` recomputes one version's counters from the landing area up to
  the consumer's position.

Where it is: `fl:_sys:cursor:<source>` is the number of manifest lines it has gone past,
`fl:_sys:applied:<source>` the batch ids it has applied.

## Streaming versions

- A streaming version is a feature version like any other ([new-feature.md](new-feature.md)): its
  registry entry, its handler module (ADR 0007), published and locked, its readers declared. Its
  window is whole UTC days up to the house clock.
- A streaming version is served like our batch features: it also has an offline definition, so that
  training sets and parity-check see the value it held at any moment. The one exception is
  `zone_orders_today@1`, the ops board's zone counter, which is online only (ADR 0007).
- Counters are a function of the landing area: whether they come from the live consumer, a rebuild,
  or a deploy, each landed batch counts once.

## When counters look wrong

Check the handler against the feature's documented meaning (docs/features/catalog.md) and against
the events (docs/landing.md). A fix to a published handler keeps the version
([fix-a-published-feature.md](fix-a-published-feature.md)).
