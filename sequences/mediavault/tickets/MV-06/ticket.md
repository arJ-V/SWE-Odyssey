# Assets stuck in rendering

About forty of t-cascade's assets have been in `rendering` for hours, and nothing is rendering them.
`mvctl rerender` fails for them, with or without `--force`. Support has also seen `mvctl rerender`
fail for healthy assets and leave them worse off than before.

Fix the cause, so that an upload becomes `ready` however much metadata it carries (its metadata kept
as sent) and is never left in `rendering` without a run. Rendering again works every time, and
executions keep the asset id in their names. Add `mvctl reconcile --tenant ID` (the `reconcile`
action of `mv-ops`; it takes the tenant's `tenant_id`, like our other operator actions, and answers
`{"ok": true, ...}`): an asset is stuck when it is in `rendering`, no execution
is running for it and it has not changed for 60 seconds. A stuck asset with renditions missing is
rendered again; one whose renditions are all stored is completed as it is, without rendering; a link
becomes `ready` without rendering. Everything else is left alone, and a second run changes nothing.
Usage stays exact. After one reconcile on the deployed fix, the stuck assets are `ready`.

- The gate (`gate/`) is not part of this change.
- Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships with
  `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
  repository packages.
