# Runbook: reviewing a contract change

For the reviewer of a pull request that adds a version of one of our subjects, or changes a reader
of another team's topic. How to write the change is schema-change.md; the rules are ADR 0001,
0016 and 0025.

## 1. The files

- A new version is a new file, `schemas/<subject>/v<N+1>.avsc`, and no registered version's file
  changed (`git diff --stat schemas/` shows one added file per new version). A registered version
  is history; editing it is refused at deploy (`v<N> differs from the registered version`).
- `schemas/registry.lock` and `gen/avro/` are regenerated (`bin/streamctl gen`), not edited.
- The code that reads the new fields changes in the same pull request: the sink, its migration,
  the API resource, the verify-sink projector, the finance export if finance reads the field.

## 2. The tests

```
go test ./pkg/registry ./internal/codegen
```

- `TestTheRepositorysContractsKeepTheirHistory`: every owned subject's versions are FULL one to
  the next (each reads the other's data), and an enum gains a symbol only after a version that
  gives it a default. A failure names the subject, the version and the reason.
- `TestTheRepositorysLockIsCurrent`, `TestTheGeneratedPackagesAreCurrent`: the lock and the
  generated code are what `streamctl gen` writes.

`bin/streamctl schemas history [SUBJECT...]` prints the same check per subject (its versions, and
each problem under it), and `bin/streamctl doctor --only repo` sums it up in its `contracts` line.

## 3. The diff, read as a reader would

```
bin/streamctl schemas diff <subject>@<N> schemas/<subject>/v<N+1>.avsc
```

shows, per named type, fields added and removed with their defaults, types and defaults changed,
renames through aliases, enum symbols and defaults, and the two verdicts: whether the new schema
reads the old data and the old schema reads the new. Both must be `yes` for an owned subject.

Then, beyond what the tools check:

- **Every new field of our contract has a default that means "not said".** A reader of an old
  record gets the default, and the sink must not mistake it for a real value.
- **Meaning does not change under a name.** A field that is to mean something else is a new field;
  the old one is deprecated in its `doc` and removed in later versions (ADR 0001, Consequences).
  Money stays minor units with a currency (ADR 0007); times stay `timestamp-millis` (ADR 0004).
- **Enums.** A symbol is added only in a version after the one that gave the enum a `default`
  (ADR 0001, rule 5).
- **Removals take three versions** (default, stop writing, remove), each FULL.
- **Producers decide when they move.** Several writer versions will be live at once for weeks
  (docs/integrations/). The sink must land a record of every version, and the test of the sink
  decodes a record of each version it can meet.

## 4. Readers of other teams' topics

Our reader (`schemas/consumers/<subject>.reader.avsc`) is not registered; the owner's versions
are what is on the topic, under their compatibility level (ADR 0008):

```
bin/streamctl schemas show <subject> --versions
bin/streamctl check-schemas --reader
bin/streamctl schemas diff <subject>@<N> schemas/consumers/<subject>.reader.avsc     # for each N
bin/streamctl inspect <topic> --scan                                             # which writers are on the topic
```

The reader must resolve every registered version (ADR 0008, point 2): `check-schemas --reader`
says pass or fail for all of them, `schemas diff` says why for one.

## 5. Before it ships

The release registers the new versions in order and the registry checks each against the one
before (ADR 0001, rule 4). Rehearse (rehearsal.md): the sandbox registers under `sbxN.<subject>`
at production's level, so a refusal there is the refusal production would give.
