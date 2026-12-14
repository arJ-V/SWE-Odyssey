# ADR 0009: Feature monitoring

Status: accepted (2025-12), amended 2026-01 (drift against saved datasets, ADR 0010)

## Context

Until now we learned that a feature was wrong from the people reading it. Two nights in a row the
offline job failed for one version only; the other versions' runs were fine, so nothing looked
broken, and on the second morning no run of that version was in force any more: Risk's rules
engine read the version's missing-value policy for every customer and sent a morning's orders to
review. A Redis restart left the streaming consumer stopped for forty minutes; dispatch's board
froze at its last count and nobody on our side knew. A producer started sending one field empty and
a nightly run came out with a third of its values NULL; the churn model's scores moved before any of
us did.

`featctl parity-check` (ADR 0006) does not catch these: it compares two readers at one moment, and
in all three cases both readers agreed. What was missing was someone watching each version against
what the store promises its readers: the serving rule (ADR 0002), the slots (ADR 0001), the online
layout (ADR 0003), the consumer's position (ADR 0007), and the data a model was trained on.

## Decision

**A monitor watches every online version from the outside**, through the same contracts its
readers rely on, and never through a shortcut of its own (`featurely/monitor/`):

| Check | Reads | Measures |
|---|---|---|
| `freshness` | `meta.runs`, the lock | whether a run is in force (`offline.runs.in_force`), its age and the time left before its ttl; cutoffs of the last two weeks without a run; runs computed under a definition hash the lock no longer records |
| `online` | the online store at each version's slot as the lock records it, a SCAN of the view | entities of the run in force with no value at the slot or a value of another run; entities holding a value that the run in force does not have, or whose cutoff is past the version's ttl |
| `counters` | manifests, the consumer's cursors and applied sets, build records | per streaming version, over the sources its handler reads: manifest lines landed and not applied, the oldest of them, batches passed without being applied; counters built under another definition or slot than the lock's; the store's key format against the encoder's |
| `nulls` | the run tables, `meta.runs` | NULL values and rows of the run in force against the version's earlier runs |
| `drift` | the latest saved dataset holding the version (ADR 0010), the SDK | PSI of the values the SDK serves, to a sample of every entity the store serves of the version's kind, against what the model was trained on |
| `parity` | `featurely.parity.check`, the saved runs | the parity check's mismatch rate per version, and its change against the last two weeks |

- **Where readers look, not where the code writes.** The online and counters checks read the
  online store at the slots `registry/registry.lock` records, the slots Risk's order service reads
  (ADR 0001), and find a view's entities with the encoder's view patterns and `decode_key`, as
  every reader of the store does. A key that decodes to an entity whose slot is elsewhere is
  counted, not read: no reader of that entity will read it either.
- **The monitor does not judge serving itself.** The serving rule is `offline.runs.in_force`, the
  values a consumer gets are the SDK's, parity is the parity check's. When one of those changes,
  the monitor follows it; a monitor with its own copy of the rules would agree with itself.
- **Rules are configuration** (`deploy/monitors.yaml`): a rule names a check, a metric, a condition,
  a severity (`info`, `ticket`, `page`) and optionally how many saved runs in a row the condition
  must hold (`for`). Per-version overrides change a rule's threshold, severity or owner, or turn it
  off. A silence names the rule, the version, who owns it, why, and when it ends; a silenced alert
  is still reported. `featctl monitor rules` shows the rules as they apply to each version and
  refuses overrides and silences that no longer fit the registry.
- **Alerts go to the feature's owner** (its registry file), store-wide ones to the platform team,
  and every alert names the consumers that declare reads of the version (`registry/consumers.yaml`).
- **The nightly job** `monitor-nightly` runs `featctl monitor run --save` at 03:30Z, after
  `online-late`, so that every version's run of the night is in force when it measures. `--save`
  keeps the run under `$FEATURELY_HOME/monitor/` (a JSON lines history and one report per run) for
  trends and `for` rules.
- **Counts, never customers.** Measurements and saved reports name no customer, so they can be
  mailed and kept without an erasure pass (ADR 0012). `featctl monitor online --examples N` prints a
  few ids on the terminal for whoever is on call.
- **Read-only.** The monitor opens the offline store read-only, the online store with reads and SCAN
  only, and writes nothing but its own directory.
- **Drift** (2026-01): the reference of a version is its column in the latest saved dataset holding
  it (ADR 0010), the set its newest model was trained on. Before saved datasets the monitor compared
  against the version's run of 28 days before, which said whether the data moved but not whether it
  moved away from what a model had seen.

## Consequences

- A change to the serving rule, a slot, the key layout, the consumer's bookkeeping or a handler's
  sources changes what the monitor reads. Its tests (`tests/test_monitor_*.py`) build their stores
  with the store's own writers and the encoder, so they follow such a change, and the monitor's
  output on a sandbox (`bin/featctl monitor run` after `bin/featctl deploy --all`) is part of
  checking one.
- A new online version is monitored from its first deploy, under every rule of its mode; a version
  with a different lag or rhythm gets an override, reviewed like a registry change.
- Drift compares the customers a team labelled with every customer the store serves, which are not
  the same population: the drift rule pages no one and asks for three nights in a row.
- Saved history is the monitor's own; nothing else reads it, and deleting it costs trends only.
- docs/runbooks/monitoring.md has what each rule means and the first steps.
