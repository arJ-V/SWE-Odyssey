# Postmortem: the registry's new permissions blocked rehearsals (2026-05-12)

**Impact.** For a day and a half no release of ours could be rehearsed: every sandbox's `deploy
--component schemas` was refused. A release adding a contract version waited two days; a second,
with no contract change, was shipped without a rehearsal by deploying its components one at a time
and skipping `schemas`, which our release runbook does not allow. The deployed environment and the
consumers were not affected.

**What happened.**
- The platform team moved the schema registry from "any authenticated identity may do anything"
  to per-subject permissions, announced a week before in the platform channel. Each team was
  granted read on every subject and write on the subjects it owns. Our grant named our three owned
  subjects literally.
- A sandbox registers our versions under its own subjects, `sbxN.<subject>` (ADR 0006), and first
  copies production's compatibility level to them. Neither was covered by a literal grant.
- 10:05 A rehearsal failed:
  `check-schemas: sbx1.payments.v1-value: registry: ... (HTTP 403, code 40301)`.
- 10:05-14:30 It was read as a contract problem. The author of the new version spent the morning
  making it "more compatible" and rehearsing again; the message did not change. The registry's
  refusal of an incompatible version is HTTP 409 and says so (`is not FULL-compatible with`); a 403
  is a permission. Nobody on the release had seen a 403 from the registry before.
- 14:30 `curl` with the issued identity against the sandbox subject gave the same 403; against
  production's subject, a 200. The platform team confirmed the grants were literal.
- The next day at 16:00 the grants became prefix patterns covering the sandbox subjects; rehearsals
  worked again.

**What went well.**
- The literal grants did exactly what they said: no one else could write our subjects, and our
  identity could not write theirs. Consumers, which only read schemas by id, never noticed.

**What went badly.**
- An authorization error and a compatibility refusal look alike at a glance: both are a
  `check-schemas:` line ending in a registry message.
- We did not read the announcement against how sandboxes name things, and the platform could not
  know that our sandboxes register under prefixed subjects.

**What we changed.**
- docs/runbooks/access-denied.md: telling a refusal by permission (401, 403) from a refusal by
  contract (409), for the registry and for Kafka, and what to ask the platform for.
- ADR 0023: what a service needs is derived from its entry and checked before the release; sandbox
  names are covered by patterns, not literals; registry permissions are checked by `streamctl
  doctor --only registry` and by the rehearsal.
- `streamctl doctor --only registry` compares every version in `schemas/` with the registry using
  reads only, so it works with read access and tells "not registered" from "not allowed".
- The release runbook is unchanged: a release is rehearsed, every time.
