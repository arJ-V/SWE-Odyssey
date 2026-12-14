# Onboarding: your first week on the feature store

For engineers joining the feature-store team, and for people from Growth, Risk, customer care or
dispatch who will change the store's code. It is a reading order and a set of things to do, not a
second copy of the docs it points at.

## Day 1: read

1. [../README.md](../README.md) and [architecture.md](architecture.md): what the store is, its
   components, how featctl runs it, what deploy does.
2. The core decisions, in this order: ADR [0002](adr/0002-time-and-runs.md) (time and runs),
   [0001](adr/0001-registry-publishing-and-slots.md) (the registry, publishing, slots),
   [0005](adr/0005-landing-protocol.md) (the landing area), [0003](adr/0003-online-layout.md) (the
   online layout), [0004](adr/0004-missing-values.md) (missing values),
   [0006](adr/0006-parity.md) (parity), [0007](adr/0007-streaming.md) (streaming).
3. [features/catalog.md](features/catalog.md) and its glossary, then
   [consumers.md](consumers.md): what we serve and who reads it.
4. The ADRs of the subsystem you will work on first: monitoring (0009), saved datasets (0010),
   scoring (0011), entities and erasure (0012), direct readers (0013), landing contracts (0014), the
   ops board (0015).
5. The [postmortems](postmortems/README.md). Most of the rules you will meet came from one.

## Day 1: run

On a workstation the featctl release is installed at `/opt/featurely-tools`, the batch hosts'
interpreter at `/opt/featurely-venv`, and Redis is yours alone. From the repository root:

```
bin/featctl deploy --all                  # your sandbox: production's copy, then your tree over it
bin/featctl validate                      # the house rules: expect no findings on main
/opt/featurely-venv/bin/python3 -m pytest # the unit tests
(cd clients/go/featread && /opt/go/bin/go test ./...)
(cd clients/ts/featread && /opt/node/bin/node --test "test/*.test.ts")
```

The sandbox is a frozen copy of production (README "Working on the store"); the house clock is
pinned to its moment by `FEATURELY_NOW`. Then look around:

```
bin/featctl registry list
bin/featctl registry show customer_sessions_30d@1
bin/featctl landing ls --source sessions | tail
bin/featctl query "SELECT ref, count(*), max(as_of) FROM meta.runs GROUP BY ref ORDER BY ref"
bin/featctl inspect <a customer id from the query above>
bin/featctl run ops_board
bin/featctl schedule list
bin/featctl monitor run
```

[reference/commands.md](reference/commands.md) has every command.

## Things that surprise people

- **`deploy --all` deletes `$FEATURELY_HOME`.** It restores production's copy every time. Keep
  scratch files elsewhere (`/tmp`), or rebuild them after a deploy.
- **The tool is not in the repository.** `bin/featctl` is a launcher; featctl and its gate are the
  platform team's release. If you think the tool is wrong, talk to them; do not work around it in the
  store.
- **Time is UTC and comes from one place.** `featurely.clock.now()`, never `datetime.now()`; in DuckDB
  through `featurely.offline.db.connect`. The hosts are in Chicago; nothing may notice.
- **Money is in cents.** `amount_minor`. Dollars only at the edge, in a column named `_usd`.
- **Ids are opaque.** A member profile is `<owner>:<n>`, but the part before the colon is where it
  started, not where it is (ADR 0012). Never parse an id to find an account; never build a key by
  hand (ADR 0003).
- **Published means immutable.** A fix to a published version is an amendment; a change of meaning is
  a new version (ADR 0001, [runbooks/fix-a-published-feature.md](runbooks/fix-a-published-feature.md)).
- **Consumers never fill.** The SDK gives values filled by each version's policy (ADR 0004).
- **One process holds the offline store.** A notebook left open blocks the night's job
  ([runbooks/offline-store.md](runbooks/offline-store.md)).
- **The Redis user cannot run `KEYS`.** Use `SCAN`.

## Making a change

1. Branch. Change the code, its tests and its docs in the same commit: an ADR for a decision, a
   runbook for what an operator does differently, the catalog for a feature's meaning, the data
   dictionary for a field.
2. Run the unit tests and `bin/featctl validate`. A gate finding names its rule and the ADR it comes
   from.
3. Deploy to your sandbox (`bin/featctl deploy --all`) and check the change where it is read:
   `inspect`, `query`, the consumer's own command, `parity-check` for a feature, `monitor run` for
   anything served.
4. A new or changed feature version: [runbooks/new-feature.md](runbooks/new-feature.md); publish it
   with `bin/featctl publish REF` (an amendment for a published one) and declare its readers.
5. Review: `.github/CODEOWNERS` names who must approve each path. A change to the online layout is
   also announced to Risk and dispatch ([runbooks/direct-readers.md](runbooks/direct-readers.md)).

## The house rules on one page

`bin/featctl validate` checks them; each points at its ADR.

| Rule | Says | ADR |
|---|---|---|
| H1-clock, H1-connect | Now only from `featurely.clock`; DuckDB only through `db.connect` | 0002 |
| H1-known-at, H1-window | Feature SQL reads `known_*` only; windows are half-open | 0002 |
| H2-registry, H2-published, H2-sql-contract | A feature is one registry file; published versions match their lock entry; SQL returns `(entity_id, value)` | 0001 |
| H2-consumer-refs | Consumers name only refs declared for them, as literals | docs/consumers.md |
| H3-key-path, H3-codec, H3-distinct, H3-vectors | Keys and fields only from `keys.py`; every dtype has a codec tag; the places versions write for the probe ids all differ; the encoder and both direct readers agree with the vectors | 0003, 0013 |
| H4-policy | Only `featurely.policy` fills | 0004 |

## Your first on-call

Shadow a week before you hold the pager. Read [runbooks/on-call.md](runbooks/on-call.md),
[runbooks/jobs.md](runbooks/jobs.md) and [runbooks/monitoring.md](runbooks/monitoring.md); know how
to rerun a night and how to tell a stalled consumer from a quiet evening. The platform team owns
featctl and the batch hosts; feature owners are in each registry file; consumers' owners are in
`registry/consumers.yaml`.
