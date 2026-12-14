# The release train

1. **Merge.** A change merges when the gate, the tests and the rehearsal pass and the reviewers approve
   (docs/engineering/code-review.md).
2. **Staging.** Every merge deploys to staging within the hour. Staging runs the soak test nightly
   (`tools/loadgen`, one skewed tenant, receivers with realistic latency).
3. **Release.** Tuesdays and Thursdays, the release manager deploys the last commit that has been on
   staging for 24 hours without an alert, with `relayctl deploy --all`, then `relayctl ops list` and
   `relayctl top` to check.
4. **After.** The release manager watches for an hour: alerts, `relayctl top`, the portal's error rate.

## What a release may contain

- Migrations: schema only, and backwards compatible with the previous release's code, because processes
  are restarted one by one (db/README.md).
- Ops steps: numbered above every step the systems have applied (ADR 0009), working on every system.
- Code that works with both the old and the new schema during the restart window.

## Freezes

No releases from 20 December to 3 January, and during a declared incident. A fix for the incident is the
exception, released by the incident's lead.

## Rolling back

A release is rolled back by releasing the previous commit's code. Migrations stay (they are backwards
compatible); an ops step that changed rows is not undone by a rollback: if it must be, the undo is a new
ops step.
