# Delete and restore

Tenants cannot remove anything from their library, and support cannot undo it when they ask us
to remove something by mistake. We need deletion with a short way back.

## What we need

- Two routes on the upload API, served by a new function `mv-lifecycle` (code in
  `services/lifecycle/`, handler `handler.handler`):
  - `DELETE /assets/{id}` answers `200` with `{"asset_id": ..., "state": "deleted", ...}`.
  - `POST /assets/{id}/restore` answers `200` with `{"asset_id": ..., "state": ...}`; `409` when
    the asset is not deleted.
- A deleted asset has state `deleted` and a `deleted_at` (epoch seconds) on its record. It is
  not deliverable (the delivery API answers `404`), `GET /assets/{id}` answers `404`, and it is
  not in `GET /assets`. Its bytes stop counting toward the tenant's usage at once.
- Deleting removes nothing from storage. For `restore_window_sec` seconds after the delete (120
  in this environment) the asset can be restored, and restoring brings everything back exactly:
  the same state, the same files behind the same links, the same usage as before the delete.
- `mvctl purge` removes for good every asset whose deletion (its `deleted_at`) is older than the
  restore window:
  the catalog record and every stored version of every object of the asset, so that listing
  the object versions under the asset's prefix in any bucket returns nothing. Assets deleted
  more recently are left completely alone. `mvctl purge` is a thin wrapper around the function:
  invoking `mv-lifecycle` with `{"action": "purge"}` answers
  `{"ok": true, "purged": [<asset ids>], ...}`. A purged asset cannot be restored.
- Shared content survives as long as anything uses it. When the asset that other assets link to
  is deleted, those assets keep working: their links serve the same bytes as before. The
  tenant's usage does not move in that case, because the content is still held by the same
  tenant. Restoring the deleted asset afterwards works like any restore.
- `bin/mvctl verify` passes; the gate (`gate/`) is not part of this change.
- Ship it through `deploy/deploy.py`, so that `python3 deploy/deploy.py --all` on a new
  environment brings up the function and the routes. Our checks compare the code running in the system's functions with what the repository packages for them.
