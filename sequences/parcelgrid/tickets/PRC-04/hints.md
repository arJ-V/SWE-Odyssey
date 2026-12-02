# What a teammate would tell you first

- **Envelope versions.** A schema per type and version lives at `schemas/<type>/v<N>.json`; the
  current version is the highest N any type has, and `gridctl verify` then wants that version
  for *every* type (the `status` message and `exception` included) and wants every consumer's
  `accepts` list in its `service.yaml` to contain the current and the previous version. The
  consumers are the enricher, the notifier and billing; `common/envelope.py` refuses a version
  that is not in `accepts` before the function sees the message.
- **Event time rules.** State and history are ordered by the event key `<time>#<source>#<seq>`,
  compared as strings: in the event's sort key, in the state's `last_event_key`, and in the
  condition on the state write. A v1 ISO string and a v2 number do not sort together, so the
  time has to be normalised (and zero-padded) before it goes into any key, and the items that
  are already stored, states included, have to be brought to the same form or old parcels stop
  taking events.
- Rewriting stored items is a backfill: an entry of `kind: backfill` in
  `projections/registry.yaml` with a `rebuild` function, run by `gridctl rebuild <name>` inside
  pg-rebuilder, and run automatically by the `seed` component on every deploy. All table writes
  go through entity classes in `model/`, and `docs/keys.md` has to describe the new key grammar.
- The exception timer's execution name and input, the status publisher, the notifier's time
  formatting, billing and the tracking API all touch `occurred_at`.
- `common/`, `model/`, `schemas/` and `projections/` are in every function's package: deploy
  every component.
