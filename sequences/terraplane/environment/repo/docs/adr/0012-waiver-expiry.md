# ADR 0012: Waiver expiry dates are reported, never enforced by the gate

Status: accepted (2025-09), after `docs/postmortems/2025-08-27-waiver-expired-mid-release.md`

## Context

A waiver (ADR 0003, `docs/runbooks/waivers.md`) lets one planned delete or replacement through the
no-destroy gate of a protected environment. Waivers are meant to be short-lived: each names the
change that will remove its cause. In practice they outlived their causes, so in early 2025 the
no-destroy check learned an optional `expires` date: past it, the waiver no longer matched.

In August 2025 a release that had been applied to dev in the evening reached prod after midnight UTC,
the night the waiver it needed expired. Prod's apply was refused half way through the release, dev
and prod ran different code for nine hours, and the renewal on-call prepared at 03:10 waited until the
morning, because nobody who could approve it was awake. The postmortem's question: what is an
expiry date for?

An expiry date is a reminder to the owning team that a cause is still open. A gate that enforces it
turns a calendar date into a failed deploy, at whatever hour the date passes, in the middle of
whatever release is running. A waiver that outlives its date is a backlog item; a release that stops
half way is an incident.

## Decision

- **The no-destroy gate does not read `expires`.** `planectl/nodestroy.py` matches a waiver on its
  addresses and its full action list, nothing else, and `gate/rules/h3_waivers.py` checks only the
  fields every waiver must have (`id`, `addresses`, `actions`, `reason`, `approved_by`).
- **`expires: YYYY-MM-DD` stays optional**, and is the date the owning team expects the cause to be
  gone. It is set when the waiver is written, from the ticket that retires the cause.
- **A report says what has lapsed.** `bin/planectl waivers expiring`
  (`planectl/commands/waivers_expiring.py`) lists every waiver as expired, expiring, current, without a
  date or with an unreadable one, and exits 1 while any waiver has expired. With the plans of every
  stack (`--plan-json-dir`) it also says whether each waiver still matches anything planned. It reads
  only the repository and saved plans.
- **A lapsed waiver is renewed or retired in daytime review**, by the owning team: renewed with a new
  date and the reason the cause is still open, or retired because the cause is gone. Neither happens in
  the middle of a release that uses it (`docs/runbooks/waivers.md` holds the format;
  `docs/runbooks/releases.md` the rule about releases in flight).
- **A waiver nothing plans any more is retired** in the change that removed its cause, or, when that
  was missed, in the next change to the waiver file. "Unused" in the report is the signal.

## Consequences

- A release is never stopped by the calendar. The gate's answer for a plan is the same at 23:59 and at
  00:01.
- Lapsed waivers are visible: platform's weekly review runs the report, and an expired waiver is a
  ticket for its owning team, not a page.
- Nothing forces a team to act on a lapsed date. We accept that: the waiver is still listed on every
  `planectl verify` run (`NOTE H3-no-destroy ...`), and an unused one is reported as such.
- A waiver file without `expires` keeps working; adding the date is a reviewed change like any other
  edit to the file, which makes the service's stacks affected (`docs/runbooks/apply.md`).

## Alternatives considered

- **Enforce, with a grace period.** Rejected: a grace period moves the failed deploy, it does not
  remove it.
- **Enforce only at the start of a release**, so a release that has started finishes. Rejected: the
  gate has no notion of a release; every stack's apply is checked on its own, and teaching it one would
  give a second place where "which waivers apply" is decided.
