# Route board wrong after rollout to a new depot

Last week the Lüneburg depot joined the network. Its parcels were bulk-loaded, and shortly
afterwards a new version of `pg-projector` was deployed. Since then dispatch reports boards that
cannot be trusted:

- The new depot's routes are missing parcels that are out for delivery: the bulk-loaded ones,
  and also parcels that went out while the projector was being deployed.
- On other routes, parcels that went out for delivery never showed up, and parcels that were
  delivered stayed on the board. Operations noticed that this happens around the moments when
  delivered parcels' state items reach the end of their retention and are removed.
- An operator ran `gridctl rebuild route-board` during the day to repair a board. Afterwards the
  board showed parcels that had been delivered while the rebuild was running.

Make the boards correct and keep them correct.

## What we need

- **Expiry is harmless.** When a parcel's state item expires (`docs/runbooks/retention.md`), that
  parcel is not on any board, and nothing else is affected: other parcels whose changes reach
  `pg-projector` together with the expiry, in the same batch of the table stream, are on (or
  off) their boards within 30 seconds like any other change. An expiry is not a status change
  and is not announced on `parcel-status`.
- **A deploy of the projector never loses changes and never repeats them.** Running
  `python3 deploy/deploy.py --component projector` while events flow must leave every change
  made before, during and after the deploy on the boards and announced once on `parcel-status`,
  and must not make `parcel-status` carry a second message for a status change that was already
  announced.
- **`gridctl rebuild route-board` is safe to run while events flow** and produces the right
  board from the table alone. Bulk-loaded parcels are on their boards afterwards. A parcel whose
  state changes while the rebuild runs ends up as its newest state says: a parcel delivered
  during the rebuild is not on the board when the rebuild has finished.
- **A runbook** for onboarding a depot, `docs/runbooks/onboard-depot.md`: what to load, what to
  run afterwards and in which order.

Nothing about the board's API or its layout in the table changes.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`; we compare the code running in every `pg-*` function with what the
repository packages.
