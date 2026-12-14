# Rollback

When a release turns out to be wrong, the only way back today is to revert the change and
release again, by hand, under pressure. We want one command.

Add `shipctl rollback <service> [--to <release_id>]`.

It makes the service run the code *and* the configuration of an earlier successful release:
the newest successful release before the current one, or the one named with `--to`.
After a rollback:

- the `live` alias is on that release's Lambda version, with no weights; no new Lambda version
  is published;
- every configuration parameter of the service in SSM holds the value that release was made
  with, so the service keeps those values on its next deploy too;
- every secret the service declares is back on the value that release used. It must be the
  same secret version the release ran with (the secret's current version id is the one it had
  then); restoring must not write a new version of the secret;
- there is a new release record with `kind` `rollback`, `status` `succeeded`,
  `target_release_id` set to the release that was gone back to, and that release's `version`
  and `config_hash`.

A rollback is a release like any other: rolling back twice returns the service to where it
started (alias, parameters, secret), and the release it leaves behind can itself be a target.

For this the pipeline has to remember what a release ran with. Every successful release, from
now on, keeps a snapshot of its full resolved configuration and of the secret versions it used,
as an object in `sy-artifacts` under `snapshots/<service>/`, with the release id in its key; the
release record's `snapshot` field holds that key.

`shipctl rollback` must refuse, exit non-zero and change nothing (alias, parameters, secrets, no
successful release record) when its target can no longer be restored: if the target's snapshot
object no longer exists the message must say that the `snapshot` is missing, and if the target's
Lambda `version` no longer exists it must say so.

`bin/shipctl verify` must pass; the gate itself (`gate/`, `bin/shipctl`) is not part of this
change. Ship anything you change in the services the usual way with `deploy/deploy.py`.
