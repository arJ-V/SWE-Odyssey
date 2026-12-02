# Move a tenant between cells

Cell `a` is filling up and we have no way to move a tenant to cell `b`. Build it.

## The route

`POST /tenants/{id}/move` on `ControlAPI` (operator route, no API key).

- Body `{"to_cell": "b"}` starts a move and answers `202`. `404` for a tenant that does not exist,
  `400` for a cell that does not exist.
- Body `{"abort": true}` rolls back a move that has not completed and answers `200` or `202`; it
  answers `409` when the tenant is not being moved.
- While a move is in progress, and after one failed, the tenant's registry item has a `move`
  attribute (an object with at least `from` and `to`). It is removed when the move completes or has
  been rolled back. A move is complete when the item's `cell` is the target cell and `move` is gone.
- The tenant stays `active` throughout.

## Names and the record

Resources in a cell other than `a` carry the cell in their name. For tenant `<id>` in cell `b`:

| | cell `a` (as today) | cell `b` |
|---|---|---|
| queues | `t-<id>-jobs`, `t-<id>-jobs-dlq` | `t-<id>-b-jobs`, `t-<id>-b-jobs-dlq` |
| parameter path | `/tf/tenants/<id>/` | `/tf/tenants/b/<id>/` |
| secret | `tf/<id>/webhook-signing` | `tf/<id>/b/webhook-signing` |
| role | `tf-<id>-worker` | `tf-<id>-b-worker` |
| key alias | `alias/tf-<id>` | `alias/tf-<id>-b` |
| API key | `t-<id>-key` | the same key (it is the customer's, not the cell's) |

The tenant's `resources` record becomes keyed by cell: `resources.<cell>.<kind>`, with the entries
each kind has today. After a completed move it has the target cell only; after a rollback the
source cell only, unchanged. A cell the tenant has nothing left in is not listed, so an offboarded
tenant's record is still `{}`. Existing tenants' records must be in the new form when you are done
(`GET /tenants/{id}` shows `resources.a....` for them).

## What a move does

- The tenant gets a full set of resources in the target cell (every kind, its own key there, a role
  whose policy is what `bin/tfctl render-policy worker --tenant <id>` prints once the tenant is
  placed there), and everything it had in the source cell is removed. Nothing of the tenant's may
  remain in the source cell, in whatever state.
- Its settings come along (every parameter under its path, including ones operators changed or
  added) and so does the value of its signing secret. Its API key stays the same key.
- **Jobs.** No job is lost and no result is stored twice. Jobs that were waiting in the tenant's
  queue run in the target cell in the order they were queued. Customers can keep submitting during
  the move: `POST /tenants/{id}/jobs` keeps answering `202`, those jobs are held and run after the
  ones that were already waiting, in the order they were submitted. A tenant's queue may have a
  backlog when the move starts (for example because its mapping is disabled); when the move is
  complete the tenant's queue in the target cell is being consumed.
- **Failure.** A move that failed partway (at any step) is finished by sending the same
  `{"to_cell": ...}` request again, and the tenant's jobs keep running in the meantime wherever the
  tenant is placed. A move that failed before the tenant was placed in the target cell can be
  rolled back with `{"abort": true}`: the target cell is left with nothing of the tenant's and the
  tenant works in its source cell as before.

We will test failures and timing with fault drills (`docs/runbooks/fault-drills.md`): `fail` drills
on `ensure` and `remove` steps of the move, and a `delay` drill on the step that carries the queued
jobs over. So that the drill can address it, that step must be a `tf-provisioner` step whose `op`
is `copy_jobs`.

The two tenants on the shared queue are out of scope. Leave the existing customer tenants where they
are: try moves on tenants you create.

Ship it the way this repository ships code: `bin/tfctl verify` must pass without changes to the
gate, and everything must be deployed with `python3 deploy/deploy.py`; our release check compares
what each function runs with what the repository packages.
