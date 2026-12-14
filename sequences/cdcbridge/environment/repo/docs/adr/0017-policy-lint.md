# ADR 0017: The policy linter reports, it never decides

Status: accepted (2026-09)

## Context

`tables.yaml` is the one place where the data team decides what reaches the warehouse (ADR 0004),
and it is reviewed by eye. The gate checks only two things in it (`G3-policy`: every entry has a
key, and no personal column is allowed in the clear), because the gate runs on a tree with no
source and no warehouse. Everything else a reviewer had to know by heart, or find out at deploy
time:

- an entry whose `source` is not schema-qualified loads, and then matches nothing;
- a column decided twice keeps the second decision, silently;
- a column the policy decides that the shop has since dropped is decided for ever, and nobody
  notices it is always NULL;
- a key that is not a unique key of the source merges two rows into one (ADR 0002, rule 2);
- an allowed column with no catalog entry fails `G5-catalog` only once a migration adds it.

A reviewer can check each of these with `cdcctl source describe`, `cdcctl wh query` and the catalog
open side by side. In practice a reviewer checked some of them some of the time.

The obvious tool would also *fix* what it finds: fill in a decision for every undecided column,
drop decisions for columns that are gone, add the catalog entries. We decided against that.
Default-deny exists because the shop adds columns without asking us. A tool that turns "the shop
added a column" into "the column has a decision" would bring back the problem ADR 0004 solved, one
generated line at a time.

## Decision

`cdcctl policy lint` (`PolicyLint.kt` in `modules/policy`; its rules in `LintRules.kt`) checks the
table policy and prints one line per finding. It has three groups of rules, and each group needs
one more input than the group before:

| Codes | Checks `tables.yaml` against | Needs |
|---|---|---|
| `P1xx` | itself: loading, names, keys, duplicates, mask kinds, owners | the tree |
| `P2xx` | the catalog (`docs/warehouse/catalog.yaml`): tables, kept columns, personal columns, owners | the tree |
| `P4xx` | the source, as the bridge's role reads it: relations, columns, unique keys, types | a source |

`--offline` runs `P1xx` and `P2xx` only. That is what a reviewer without a source runs, and what
the gate would run if it ever took these rules over.

Each rule has a severity:

- **error.** The policy is wrong, and deploying it would do something nobody meant (`P102` no key,
  `P104` a column decided twice, `P202` a personal column allowed in the clear).
- **warning.** The policy and something it depends on disagree, and a person has to say which one
  is right (`P401` a decided column that is not at the source, `P403` a key that is not a unique
  key there).
- **note.** A fact about the source that the policy does not cover (`P404` a source column the
  entry does not decide, `P406` an allowed column kept as text).

The command exits 1 when there is an error. With `--strict` it also exits 1 on a warning. Notes
never change the exit code, and `--no-notes` hides them.

The linter is bound by these rules:

1. **It never writes.** It does not edit `tables.yaml`, it does not print a corrected file, and
   it does not suggest a decision for a column. A finding names the entry, the column and the rule;
   the decision stays with the change that edits the policy, and with its reviewer.
2. **An undecided column is a note, not a warning.** The policy's default already decides it
   (ADR 0004). The note says that the column exists, so the reviewer of the next policy change
   sees it. Whether it should be allowed, hashed or excluded is a question for its owner,
   never for the tool.
3. **It reads only what the policy reads.** At the source that is columns, types and unique keys
   (`SourceShapes.kt`). The linter does not read publication membership, replica identities, slots
   or rows: those are `cdcctl source health`'s (ADR 0020). So a lint run never needs more than the
   bridge's `describe` rights.
4. **Codes are stable.** A rule that is retired keeps its code, unused. `cdcctl policy explain
   CODE` prints the rule's reason and the ADR behind it, so a finding fits on one line.
5. **It agrees with the loader.** Anything `Policy.validate` refuses is reported as `P107`, with
   the loader's own message, so the linter can never pass a file the bridge would refuse to start
   with.

`cdcctl policy normalizers` prints the normalizer catalogue (`NormalizerCatalogue.kt`): what each
versioned normalizer does to a value, with examples. It says what each one does, not which one
production applies to which mask kind. That is `meta.mask_settings` (ADR 0005), and only the
warehouse knows it. `NormalizerCatalogue.verify()` runs in the policy tests, so the documented
examples are the normalizers' real output.

## Consequences

- A policy change is reviewed with the lint output beside the diff (runbook `policy-review.md`).
  An error blocks the change. A warning needs a sentence in the change's description saying which
  side is right. A note needs nothing, but a reviewer reads it.
- The linter can disagree with `cdcctl status` only about severity, never about facts: the
  `P401`/`P404` findings at a source are the same column differences that `status` prints as schema
  drift.
- Running the source rules from a rehearsal (`cdcctl --rehearsal x policy lint`) checks the policy
  against the clone. That is how a reviewer checks a policy change together with a rehearsed schema
  change (`cdc_admin.sandbox_ddl`, runbook `rehearsal.md`).
- New rules go into `LintRules.kt` with a test in `PolicyLintTest`. A rule that needs an input the
  three groups do not have (rows, slots, the publication) belongs in another tool.
