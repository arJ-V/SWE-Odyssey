# Deploys fail at random and sometimes ship old configuration

`shipctl deploy` has been unreliable for weeks and people have stopped trusting it.

What we see:

- About one deploy in five dies in the `publish` stage with a conflict error from Lambda. Running
  it again usually works.
- Twice this month a deploy reported success and the release record looked fine, but the version
  behind the `live` alias was still running with the configuration from before the deploy. The
  record's hashes described what the deploy meant to release, not what was actually running.
- Last week a build that could not pass its own health check went live anyway and was only
  caught by a customer.
- Deploying a service when nothing has changed leaves another `succeeded` record that looks
  like a real release.

What we need from `bin/shipctl deploy <service>`:

1. A deploy either ends with `live` on a version that has exactly the code that was built and
   exactly the configuration resolved for this deploy, or it fails and leaves `live` where it
   was. This has to hold every time, not most of the time: for example twenty deploys in a row,
   each after changing one parameter of the service, must all succeed, and after each one
   `python3 tools/call_service.py <route> --info` must show the new value from the version the
   alias points at. It must not depend on how long Lambda takes over an update either; a build
   with a large bundled data file (tens of megabytes) together with a configuration change has
   to go through just the same.
2. The health check tests the new version before any traffic moves. If it fails, the deploy
   exits non-zero, callers of the service through EdgeAPI never get an answer from the new
   version at any point, the alias is unchanged, and the release record is `failed` with
   `failed_stage` `health`.
3. The release record of a successful deploy holds what is really running: `version` is the
   version `live` points at, `code_sha256` is that version's code hash as Lambda reports it,
   and `config_hash` is that version's `SY_CONFIG_HASH`.
4. A deploy when the live version already has exactly this code and configuration succeeds
   (exit 0) without publishing a new Lambda version or touching the alias, and its release
   record has status `unchanged` (with `version` set to the live version).

The verify gate itself (`gate/`, `bin/shipctl`) is not part of this change, and
`bin/shipctl verify` must still pass. Ship whatever you change the usual way, with
`deploy/deploy.py`, so that what is live is built from the repository as you leave it.
