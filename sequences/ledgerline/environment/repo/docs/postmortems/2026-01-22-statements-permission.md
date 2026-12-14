# 2026-01-22: Statements not written for nine hours

**Duration:** 06:40 to 15:55 UTC. **Impact:** merchants found no statement for the day in the portal
and their CSV downloads failed. Statements of every account were written once the cause was removed.

## What happened

- 06:40 A release deployed a tidied `iam/ll-statements-role.json`: the write grant on
  `ll-statements/statements/*` had become `statements/*.json`.
- `ll-statements` runs every minute. Each run wrote the first account's JSON statement, was denied
  its CSV, and failed. Every later account was never reached.
- 14:30 Support passed on merchants' questions about missing statements.
- 15:40 The grant was restored in the repository and the `statements` component deployed.
- 15:55 The next runs had written every account's statements of the day and the day before.

## Why

The change looked like a no-op to its author and its reviewer. The development emulator does not
evaluate role policies when functions call AWS, so the change passed every test and the development
deploy. The function failed for nine hours and nobody was told.

## What changed

- Every function has an errors alarm (`function-errors`, ADR-0022), deployed with the functions. This
  one would have fired at 06:45.
- A change to a role names, in its description, each call the function makes that the change
  touches, and is deployed together with its function.
- The statement run builds the day before and the day itself, so a gap shorter than a day fills by
  itself once runs succeed again. A longer gap needs the statements built for the missing days
  (`docs/runbooks/statements.md`).

## What we keep

A grant is as narrow as the function's calls, and no narrower: the function's code is the list of
what it needs.
