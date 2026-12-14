# ADR 0025: Checking a contract's history before the registry does

Status: accepted (2026-09). Changelog at the end. Extends ADR 0001.

## Context

The registry is the final judge of a new version of an owned subject (ADR 0001, rule 4): the
release registers it, and the registry refuses it if it is not FULL compatible with the version
before. That refusal comes at deploy, in a rehearsal at best, and the registry's reasons are terse.
Most incompatible versions we have written were visible in the files: a field added without a
default, an enum symbol added in the same version as the enum's default.

## Decision

1. **The history of every owned subject is checked offline, in `go test`.**
   `registry.CheckHistory(root)` reads `schemas/<subject>/v1.avsc ... vN.avsc` and checks each
   version against the one before at FULL: the new schema reads data written with the old
   (backward), and the old schema reads data written with the new (forward).
   `TestTheRepositorysContractsKeepTheirHistory` fails on any finding.
2. **Avro resolution is hamba's**, the library `codec.Reader` decodes with, so a version the check
   accepts also decodes in our consumers. The registry's own check remains the final word at
   deploy; the two agree on every rule we know of.
3. **The enum rule is its own finding** (ADR 0001, rule 5): for each enum that gains a symbol, the
   version before must already give that enum a default. The finding names the enum, the symbol
   and the version that should have come first.
4. **Other levels are available for other questions.** `registry.CheckVersions(subject, versions,
   level)` also checks `FULL_TRANSITIVE` (each version against every earlier one), `BACKWARD` and
   `FORWARD`. Owned subjects are FULL and are checked at FULL; the other levels are for reviewing a
   subject someone proposes to own, or for reading what another team's level allows.
5. **Readers of other teams' topics are not part of this check.** Their writers are in the
   registry, not in our tree; `streamctl check-schemas --reader` resolves our reader against every
   registered writer version (ADR 0001, rule 7), and `streamctl schemas diff` shows the differences
   one pair at a time.
6. **A report for people.** `registry.WriteHistoryReport` writes one line per subject (its
   versions and verdict) and the findings under it, the form a review comment can quote.

## Consequences

- `go test ./pkg/registry -run History` and `streamctl schemas history` answer "will the registry
  take this version?" in a second, without a registry.
- A version that passes here and is refused at deploy is a disagreement between hamba and the
  registry: report it, and the test gains a case.

## Changelog

- 2026-09: first version.
