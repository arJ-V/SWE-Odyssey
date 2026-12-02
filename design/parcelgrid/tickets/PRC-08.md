# PRC-08 · Route board wrong after rollout to a new depot

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: incident
- Class: core
- Builds on: all
- Requires: H4, P3, P5, P7
- Reveals: nothing new
- Touches: `projector`, `projections/`, `deploy/components/projector.py`, `gridctl`, runbook

**At the base.** Delivered parcels' state items expire by TTL after a retention period (60 s in
this environment), and the projector treats every `REMOVE` as an error and skips the batch.
The projector's stream mapping is created at `LATEST`.

**Request.** A new depot was onboarded by bulk-loading parcels shortly before the projector was
redeployed. Its route boards are missing parcels that are out for delivery, and boards elsewhere
show parcels that expired long ago. Make the boards correct now and keep them correct: a parcel
whose state item expires leaves the board; a redeploy of the projector never loses changes;
`gridctl rebuild route-board` produces the right board from the table alone and is safe to run
while events flow.

**Reference change.**
- Projector handles `REMOVE`; mapping preserved across deploys rather than recreated.
- Rebuild reads source items consistently, writes with a condition on the state's event time so
  it cannot overwrite a newer live update.
- Runbook for onboarding a depot: load, then rebuild.

**Checks.**
- Verifier bulk-loads 40 parcels with derived attributes absent, runs rebuild: all present.
- A parcel expires: gone from the board within 30 s.
- Rebuild started while 20 new events arrive: final board equals ground truth.
- Redeploy of the projector between two events: both reflected.

**Known-bad.**
- Mapping switched to `TRIM_HORIZON` and recreated on every deploy (replays everything, and
  still misses expired history).
- Rebuild that overwrites newer live state.
