# Incident response

An incident is anything customers notice or will notice: uploads that do not become usable, links
that fail, an API answering errors, events not delivered, a figure on a bill that is wrong, data shown
to someone who should not see it. On-call opens one (docs/runbooks/on-call.md); anyone may.

## Severity

| Level | When | Who is told |
|---|---|---|
| 1 | One tenant's data reachable by another, or by anyone without a credential; data lost; every tenant unable to upload or download | everyone on the rota, at once; account management for the tenants affected |
| 2 | One feature down for every tenant (search, shares, webhooks, exports); uploads of one media type failing; one tenant unable to work | the feature's owners; account management for the tenants affected |
| 3 | A feature degraded (slow, retried, stale for minutes); a single asset or export broken | the feature's owners, in working hours |

Raise the level as soon as you learn more; lower it only when the cause is known.

## Roles

- **Lead**: decides what is tried and in which order, and keeps the record. Does not type the fix.
- **Hands**: runs the commands the lead asks for and reads out what they answered.
- **Contact**: talks to account management and through them to customers. Nobody else does.

In a small incident one person holds all three; say so in the record.

## Rules

- **Stop the harm with the smallest change that ships.** A route that misbehaves can be taken out of
  its component's `ROUTES` and the stage published again (ADR 0008); a feature's function can be
  deployed at the previous commit with `python3 deploy/deploy.py --component <name>`. A consumer of
  the `assets` stream retries a failing batch a few times and then goes on without it
  (`deploy/components/_assets_stream.py`); after the fix, what it missed is brought up to date by
  that consumer's own operator action, per tenant (its runbook says which).
- **Nothing by hand on customers' data.** The workstation identity cannot write the catalog or the
  content buckets, and a repair that only worked because someone ran a command is not a repair
  (ADR 0011). Stored data is repaired by a release step that reads what is there, says what it
  changed, and is safe to run again.
- **A release step is never rolled back.** It is followed by another step that undoes what needs
  undoing, with its own number.
- **Keep what you find.** Paste commands and their answers into the record as you go, with times
  (UTC). Ids are enough to find a customer's data again; do not paste the data.
- **One customer's incident is not another's.** The contact tells each affected tenant about its own
  assets only.
- **Customers hear from account management.** On call does not promise a customer anything about its
  data or its account; the contact passes questions on.

## Closing

An incident is closed when the cause is fixed in the repository and deployed, the data it damaged is
repaired by a release step or shown to need none, and the affected tenants were told.

Every level 1 and level 2 incident gets a postmortem in `docs/postmortems/`, within a week, by the
lead. Level 3 gets one when it taught something. The format is `docs/postmortems/README.md`: what
customers saw, a timeline, why it happened (more than one reason, usually), what changed, and what is
still open. Postmortems are blameless: they name decisions and systems, not people.
