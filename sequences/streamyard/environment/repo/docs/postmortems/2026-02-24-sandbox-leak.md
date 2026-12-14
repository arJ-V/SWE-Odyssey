# Postmortem: forgotten sandboxes filled the database server and the brokers (2026-02-24)

**Impact.** For most of a working day nobody could create a sandbox, rehearse a release or run the
integration tests against the shared database server. One release slipped by a day. The deployed
environment was not affected, but it came within a few hours of it: the database server's volume
reached 91% and the brokers' 78%.

**What happened.**
- Sandboxes (ADR 0006) were new in December 2025, with no limit on how many could exist. Each is a
  copy of the production template database and of every production topic, partition by partition,
  on the same server and the same brokers as the deployed environment.
- Over three weeks, rehearsals and experiments left eleven of them behind. `streamctl deploy
  --rehearse` printed how to drop its sandbox at the end of a long output, and nobody did; two
  people kept one each "for later"; a laptop that went to sleep during `sandbox create` left one
  with its database and none of its topics.
- 09:40 `sandbox create` failed with "could not extend file" from Postgres. The person retried
  twice, leaving two more half-made sandboxes.
- 10:15 The platform team's disk alert on the database server reached us. `sandbox list` showed
  nine sandboxes; there were thirteen. It listed only databases, so the copies whose database had
  gone but whose topics were left, and the reverse, were invisible to it.
- 10:30-15:50 We worked out who owned each sandbox from rehearsal output pasted into pull
  requests, chat history and the open connections in `pg_stat_activity`, and dropped them one by one. `sandbox drop` failed on the
  ones without a database, and their topics were deleted with `rpk`.

**What went well.**
- No sandbox wrote to production: namespaces (ADR 0006) kept every copy apart, including the
  half-made ones.

**What went badly.**
- No limit, no owner, no list we could trust.

**What we changed.**
- At most two sandboxes are live; `sandbox create` refuses a third and names the live ones (ADR
  0006, 2026-03).
- `sandbox list` and the limit count a sandbox as live if either its database or any of its topics
  exists, and `sandbox drop N` removes whatever of it there is: database, topics, groups and its
  registry subjects.
- A sandbox has one owner and is dropped when the work is done (ADR 0028).
- `streamctl doctor` reports live sandboxes against the limit at the start of every session.
