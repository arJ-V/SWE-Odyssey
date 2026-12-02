# Half the system rounds differently

Finance found prices that disagree by one minor unit depending on how they entered the system.
A price with exactly half a minor unit, `10.005` USD for instance, becomes 1001 when it is sent
to `PUT /prices/{sku}` or comes in through an import, while a promotion that lands on a half is
rounded the other way (30% off 1.65 is served as 1.16). The pricing rules say half to even
everywhere. And when we looked into why this had not been fixed long ago, it turned out that
nobody is sure which version of the shared code each function is running after a deploy.

## What we need

**One rounding.**
- Everything that turns an amount into whole minor units rounds half to even: `10.005` USD is
  1000, `10.015` is 1002, `0.125` is 12, `2.675` EUR is 268, `1200.5` JPY is 1200, `1201.5` JPY
  is 1202. The API, imports and the cache agree on every such price, and promotions keep
  rounding the way they do.
- There is one implementation of rounding, in `common/money.py`. No other module under `common/`
  or `services/` quantizes amounts on its own.

**One shared code version, and a way to get there.**
- Every function in `infra/functions.yaml` runs the same version of `mf-common`: the newest
  published one, whose content is what the repository's `common/` builds. Each function's
  `layer_version` in `infra/functions.yaml` is the version it actually runs, and
  `infra/rollout.yaml` records no rollout.
- New command `feedctl rollout-layer`: it moves every function that is not on the newest
  published version of `mf-common` to that version, one function at a time. After each function
  it updates that function's `layer_version` in `infra/functions.yaml` and records the progress
  in `infra/rollout.yaml` in the format that file documents (`layer`, `from_version`,
  `to_version`, `done`), so that `feedctl verify` passes while a rollout is under way and fails
  if functions are left on two versions without that record. When the last function has moved,
  the record is cleared (`rollout: null`) and all `layer_version`s are the new version.
  `feedctl rollout-layer --stop-after N` moves at most N functions and stops, leaving the
  rollout in progress; running the command again finishes it.
- Deploying no longer changes layer versions behind our backs: `deploy.py --component <one
  component>` does not publish a version of `mf-common` and does not move any function to
  another version. A new version is published only when `common/` has changed.
- `deploy.py --all` on its own still leaves the account in the state described above.

## Done means

- Everything is deployed with `deploy/deploy.py` and the new command; what runs in the
  functions, shared code included, is what the repository builds.
- `feedctl verify` passes. The verify gate itself, the fault-drill hooks, `common/parity.py`
  and `common/clock.py` stay as they are.
- We will run `feedctl rollout-layer` and a single-component deploy ourselves, from a copy of
  the repository, with the operator's credentials.
