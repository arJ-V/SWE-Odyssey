# 2025-12-09: a gate rule refused a correct migration, and nearly got an allowlist entry

**Summary.** `G4-migrations` refused any migration line that contained one of the words `insert`,
`update`, `delete`, `copy`, `truncate`, `drop`, `rename` or `alter`, anywhere outside a comment
line. A migration in the 3.11 release added a column with a catalog-style column comment that
read "shop time of the last update". The gate refused the migration as "rows written in a
migration". The release was held for a day. The first proposed fix was an allowlist entry
exempting the file from `G4-migrations`. Six weeks after the 2025-10 allowlist postmortem, that
would have been the same mistake again. Nothing reached production. The rule was narrowed to
statement shapes.

**What happened.**

- 2025-12-08 16:10 The release branch's `cdcctl verify` failed: `G4-migrations
  warehouse/migrations/00NN_...sql:4: rows written in a migration`. Line 4 was a `COMMENT ON
  COLUMN` statement whose text contained "update".
- 16:30 The author proposed an allowlist entry for the migration's path, with the reason "false
  positive". Under the rule from the 2025-10 postmortem, the entry needed the data platform lead's
  review.
- 17:05 The lead declined the entry. An allowlist entry exempts a path from a rule for every later
  change to that path. A migration file never changes after it is applied, but nothing in the gate
  knows that, and the precedent would have been "allowlist what the gate gets wrong".
- 17:20 The comment's wording was changed to avoid the word, and the release passed the gate.
- 12-09 The team agreed the rule had to change, and wrote this postmortem.
- 12-15 The narrowed rule shipped with the gate's next build.

**Impact.**

- The release was held for a day.
- A column comment was reworded to satisfy a tool rather than its readers.
- No production impact.

**Why.**

- *Words, not statements.* The rule was written in an afternoon in 2024, to stop migrations that
  write rows, drop or rename things, or change types (ADR 0008). It matched the words. Every
  migration until then had been `CREATE TABLE`, `CREATE VIEW` and `ALTER TABLE ... ADD COLUMN`
  without comments, so a word match had never met a sentence.
- *`alter` matched too much as well.* The same rule would have refused `ALTER TABLE ... ADD
  COLUMN`, which is how most migrations add columns, except that `ADD COLUMN` lines had been
  written on their own line after the `ALTER TABLE` line by habit. The rule was right by accident.
- *A broad rule creates pressure to exempt.* When a gate refuses correct code, people route
  around the gate. The allowlist is the easiest route, and it is the one that weakens the rule
  for every later change.

**What went well.**

- The allowlist review from the 2025-10 postmortem worked as intended: the entry was declined, and
  the reason was written on the change.
- The gate's failure line named the rule, the file and the line, so the cause took minutes to find.

**Fixes.**

- `G4-migrations` matches statement shapes: `insert into`, `update <relation> set`, `delete from`,
  `copy <relation>`, `truncate`, `drop table|column|schema|view`, `rename to|column`, and `alter
  column ... type`. Comment lines are skipped. `G1-apply-path` already matched shapes
  (`insert into`, `update`, `delete from`, `merge into`, `copy`, `truncate` followed by a `raw.` or
  `hist.` relation). The two rules are now written the same way.
- `cdc-gate rules` prints every rule with the ADR behind it, and the gate's failure lines say
  which rule fired. A refusal that looks wrong is raised with the data platform lead as a rule
  change, never as an allowlist entry.
- The allowlist (`gate/allowlist.yaml`) is for code that is allowed to do what a rule forbids
  (the legacy dump writing `raw`, ADR 0012). It is not for code a rule misreads.

**Known limits.** A rule that reads text can still misread it. `copy <relation>` would match a
comment statement whose text contains "copy of". We accept that. A misread is fixed in the rule,
by the process above.
