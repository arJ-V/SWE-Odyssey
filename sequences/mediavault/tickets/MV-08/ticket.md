# Assets stuck in rendering

About two dozen assets, all recorded newsroom interviews with long transcripts in their
metadata, have been in `rendering` for hours. Nothing is rendering them: no execution of the rendition machine is
running for any of them. `mvctl rerender` fails for them, with or without `--force`. Support
has also noticed that `mvctl rerender` fails for perfectly healthy assets that were uploaded
through the pipeline, and leaves them worse off than before.

## What we need

- **Fix the cause.** An upload becomes `ready` however much metadata it carries (an asset with
  300 KB of metadata included; its metadata is kept as sent). An asset must not be left in
  `rendering` when no run was started for it.
- **Rendering again works every time.** The `rerender` action of `mv-ops` (`mvctl rerender`)
  succeeds on an asset as often as it is asked, each time ending with the asset `ready` again.
  Executions of the rendition machine keep having the asset's id in their name.
- **`mvctl reconcile`**, a thin wrapper around a new action of `mv-ops`: invoking the function
  with `{"action": "reconcile"}` answers `{"ok": true, ...}` after it has looked at every asset
  that is stuck and set each on its way to the state it should be in. An asset is stuck when it
  is in `rendering`, no execution is running for it, and it has not changed for at least 60
  seconds (`updated_at`). For a stuck asset:
  - when renditions are missing, rendering is started again, and the asset becomes `ready`
    with all of them once that run finishes. This must also work for an asset that had an
    execution before, under whatever name that execution had;
  - when every rendition that applies to it is already stored, it is completed as it is,
    without being rendered again: `ready`, with its renditions counted as for any other asset;
  - when it is a link (`linked_to`), it becomes `ready` and is never rendered.
- Reconcile leaves everything else alone: assets that are being rendered right now (uploads in
  progress must end `ready` after exactly one execution each, however often reconcile runs
  meanwhile), and assets in any other state, deleted ones included.
- It is safe to run repeatedly: a second run right after the first changes nothing and starts
  nothing.
- Usage stays exact through all of it: after reconcile, `used_bytes` of every tenant is what
  its assets hold.
- After one `reconcile` run on the deployed fix, the stuck interviews of the seed library become
  `ready` with all their renditions.
- `bin/mvctl verify` passes; the gate (`gate/`) is not part of this change.
- Ship it through `deploy/deploy.py`. Our checks compare the code running in the system's functions with what the repository packages for them.
