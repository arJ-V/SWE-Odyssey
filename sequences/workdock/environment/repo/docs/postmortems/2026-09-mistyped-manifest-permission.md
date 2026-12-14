# "React to comment" vanished for members and guests: a mistyped permission (2026-09-15)

Status: final
Duration: 2026-09-15 14:20 to 2026-09-17 09:05 UTC, about 43 hours
Impact: in the three workspaces piloting comments, the command palette did not offer "React to
comment" to members and guests, and integrations whose tokens carried `comments.write` were answered
`403 forbidden` on `comments.react`. Owners and admins were not affected. Nothing was changed wrongly;
reactions people wanted to give were not given.

## Summary

A pre-release of the comments extension (0.9.0, for the pilot, when reactions were given from the
palette only) declared `comments.react` with the permission `comments.moderate` instead of
`comments.write`. The gate checks that a manifest names a permission that exists, and this one does.
The contract's diff showed the operation's `x-permission`, and nobody compared it with what the
extension's README says. The browser checks signed in as an admin. The fix was one line. Reviews now
read a new or changed `x-permission` against the extension's "who may do what", as a compatibility
question.

## Timeline (UTC)

| Time | What | Source |
|---|---|---|
| 09-15 14:20 | Comments 0.9.0 deployed to the pilot | deploy notes |
| 09-15 15:02 | First `403` on `POST /api/w/:ws/cmd/comments.react` with a token: a pilot customer's chat bridge, scopes `projects.read`, `comments.write` | access log |
| 09-15 to 09-17 | 38 refused token requests to `comments.react`, from two integrations | access log |
| 09-16 16:50 | A pilot workspace's owner writes: "my team can't find React in the palette, I can; and our bridge gets 403" | support ticket |
| 09-17 08:10 | The extension's author reads the ticket; the contract shows `comments.react` with `x-permission: comments.moderate` | the author |
| 09-17 08:40 | Fix reviewed: the manifest line, the regenerated registries, the contract's diff (`x-permission` back to `comments.write`) | review |
| 09-17 09:05 | Deployed; the bridge's next reaction is answered `200`; members see the command again | access log, the owner |

## What happened

A command's permission is declared once, in its extension's manifest (ADR 0002), and every place that
asks reads it from there: the palette asks `can()` with the person's role before offering the command
(ADR 0003); the contract carries it as `x-permission` (ADR 0010); a token may call the command only if
its scopes include it (ADR 0009). One wrong word in the manifest was therefore consistently wrong
everywhere. That is the point of the design, and here it worked against us: nothing disagreed with
anything else, so nothing looked broken to the people who could see it all.

The draft of the extension had a "hide comment" command for moderators, declared with
`comments.moderate`. It was removed before the pilot, and `comments.react` was written by copying its
manifest entry and changing the id and title, not the permission.

The two halves of the impact were found differently. A command the palette does not offer makes no
request, so the members' half left no trace anywhere; we know of it only from the owner's report. The
integrations' half is in the access log line by line, because the access log records every request
made with a token, refused ones included.

## Why it was possible

- **The gate checks existence, not intent.** `H3-permissions` refuses a permission that is not in the
  map (ADR 0003: "the rules check what is declared"). A real permission in the wrong place passes. No
  rule can know which permission a command should need.
- **The contract's diff was not read for permissions.** The release added a dozen operations to
  `docs/api/openapi.json`; their `x-permission` lines were in the diff, and the reviewer read the
  shapes.
- **The checks ran as the most privileged person.** The extension's browser checks signed in as
  `dev.admin@workdock.test`. A permission that is too strict cannot fail a check run by an admin.

## What went well

- The fix was one line, regenerated artefacts, and a contract diff that showed exactly the change.
- The access log listed every refused token request, so support could tell the pilot customers which
  of their bridge's reactions had been lost and when.

## Actions

| Action | Where | Owner | State |
|---|---|---|---|
| A new or changed `x-permission` in the contract's diff is read against the extension's README table ("Who may do what") in review | `docs/runbooks/release.md`, "Before it ships"; ADR 0010, "Compatibility" | API team | done |
| An extension README states who may do what, per command | `extensions/comments/README.md` (the pattern for new extensions) | extension authors | done |
| Browser checks of a feature several roles use run as the least privileged role that may use it | `docs/runbooks/testing.md` | API team | open |
| Adding a permission or a scope: decide, then check the roles that hold it | `docs/runbooks/token-scopes.md`, `docs/runbooks/roles-and-permissions.md` | API team | done |

## Lessons

- A permission that is too strict and one that is too loose are the same mistake, found by different
  people: the first by the people refused, the second by nobody until it is used. Read both in review.
- Copying a manifest entry copies its permission. Write each command's permission from the README's
  table, not from the entry above it.
- "Every place agrees" is not "every place is right". One source of truth needs one careful reading.
