# Retention enforcement

Every event type has a retention class, and nothing has ever acted on it: the lake keeps
everything forever. Legal wants retention enforced before the next audit, and one tenant has to be
exempt while a dispute is open.

## What we need

Two new commands, `lakectl retention plan` and `lakectl retention run`, each with optional
`--tenant T` and `--dt DATE` to narrow them to one tenant and/or one date. They run as maintenance
operations on `al-ops`: `{"op": "retention-plan"}` and `{"op": "retention-run"}`, with optional
`tenant` and `dt`.

An event is **due** when it is older than the retention class of its type allows, counted from the
event's own `ts`. Durations are shortened in this environment: the `90d` class is 120 seconds
here. The other classes keep their length.

- **`plan`** changes nothing. It answers `{"status": "ok", "due": [...]}` with one entry per part
  that holds due events: `{"tenant", "dt", "part" (five digits), "due" (number of due events),
  "total" (events in the part), "action"}`, where `action` is `"expire"` when all of the part's
  events are due and `"rewrite"` otherwise. Parts without due events are not listed.
- **`run`** removes the due events and answers with `status: ok`.
  - A part can hold several types. A part is removed whole only when everything in it is due;
    otherwise it is rewritten without the due events and keeps the others.
  - Removal means every stored version: after a run, no version of any object still contains a
    due event, and a part that was removed whole has no stored version of its object left at all.
  - The chain still verifies. The index items of the parts stay as they are; a part that was
    rewritten or removed has a record of it, as our rules for changing stored parts require (for a
    removed part: a record of kind `expired` that keeps the hash of the object).
  - A second run with nothing due changes nothing.
- **Legal hold.** A tenant with `legal_hold: true` in the tenants file is skipped entirely by both
  commands: nothing of it is listed, nothing of it is changed. `t-harbor` is under legal hold as of
  now.
- **The vault follows.** After a run, a vault entry that was referenced only by removed events is
  gone, from the vault and from its backup. Entries that a remaining event still references stay.
  Erasures that were processed earlier stay in effect and their proofs are untouched.
- **Queries say when something is gone.** `GET /events` gets a boolean `expired` in every answer:
  `true` when a part that held events of the requested range has been removed whole by retention,
  `false` otherwise (a rewritten part does not count). A query over a range that only removed parts
  covered returns no events and `expired: true`.

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code
uploaded by hand is flagged. `bin/lakectl` gets the new subcommand; leave the rules of the gate
(`gate/`) as they are.
