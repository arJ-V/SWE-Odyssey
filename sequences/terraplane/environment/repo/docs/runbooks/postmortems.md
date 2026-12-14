# Runbook: writing a postmortem

Last reviewed: 2026-06

Why we write them and when: ADR 0016. The format and the index: `docs/postmortems/README.md`.

## Rules

1. **One owner, named when the incident closes.** Usually the commander or the on-call engineer of the
   owning team. The owner writes; the commander, the owning team and team-platform review.
2. **Five working days.** A postmortem written later is written from memory instead of from the
   timeline. If a follow-up needs longer, the postmortem says so and is committed anyway.
3. **File name `<date>-<what>.md`** in `docs/postmortems/`, where the date is the day the incident began
   (UTC) and `<what>` is a few lowercase words joined by hyphens. Add a row to the index in
   `docs/postmortems/README.md` in the same change.
4. **Blameless, and no names.** Teams and roles only ("the on-call engineer of team-finance", "the
   commander"). Describe each decision with what was known when it was taken. "Should have" is a
   follow-up, not a finding.
5. **Causes are mechanisms.** Each item under "What went wrong" is something about the system, the
   tools or the process that let the incident happen or grow: a missing check, a default, a gap in a
   runbook. If the only cause you can find is a person's mistake, keep looking for what made the mistake
   easy.
6. **Keep "What went right".** It records what limited the damage, so that a later change does not
   remove it unknowingly. A check that saved us is worth a line even if it is obvious.
7. **History, not configuration.** Do not record values the account runs with, identifiers of live
   objects, outputs of `planectl inventory`, `drift` or `keys report`, or anything that describes the
   account as it is now. Numbers that matter to the story (minutes, message counts, a size) are given
   as they were at the time, once. A reader must never be able to use a postmortem as a source for what
   to configure (ADR 0016).
8. **No customer data, credentials or tokens**, even redacted fragments.
9. **Every follow-up has a state and a place.** "done", "in progress (ticket)" or "not doing (why)",
   and the file that holds the rule or the fix: an ADR, a runbook, a policy, a gate rule, a module.
   A follow-up without a file is a wish.
10. **A follow-up that changes a house rule changes the rule's file**, not only the postmortem. The
    ADR made because of an incident names the postmortem in its status line (ADR 0012 and ADR 0020 do).

## The timeline

- UTC, minute resolution, from the first cause (often hours or days before anyone noticed) to the
  all-clear.
- Actions as they were announced in the incident room, with who did them as a role.
- Mark decisions explicitly ("The commander decides to revert"), so the reader sees where the
  incident turned.

## Review

- The review is a change review of the file. Reviewers check the rules above, in particular 4, 7 and 9.
- A postmortem is never rewritten after it merges, except to update follow-up states. A later finding
  goes into a new section, dated.
