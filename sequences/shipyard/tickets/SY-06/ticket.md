# Dependency-aware releases

`svc-cart` calls `svc-pricing`. Last month a cart release that needed a new pricing behaviour
went out a day before the pricing release it needed. The pipeline should know what depends on
what.

**Declaring it.** A service's `release.yaml` may list
`depends_on: [{service: <name>, min_release: <n>}]`. `min_release` is a release number of the
other service, as that service's manifest states it in `release_number`. `svc-cart` should
declare that it needs release 3 of `svc-pricing`.

**Checking it.** A deploy gets a new stage called `deps` that runs before anything is built or
published. `shipctl deploy <service>` fails there (release record `failed`, `failed_stage`
`deps`, no new Lambda version, alias untouched) if the live release of a dependency has a
lower release number than `min_release`. Live means what is actually released: an attempt at a
higher number that failed does not count.

**Planning.** `shipctl plan` prints the services whose build differs from what is live, in the
order they have to be released: a service after everything it depends on. With `--json` it
prints an object whose `order` is that list of service names (empty when nothing needs a
release).

**Releasing everything.** `shipctl deploy --all` releases what `shipctl plan` lists, in that
order, one service at a time, so that a dependent starts only after its dependency has been
fully promoted and recorded. It stops at the first failure and exits non-zero; the services
after the failed one are not attempted at all (no release record, nothing published, alias
untouched). It exits 0 when everything in the plan was released.

**Gate.** `shipctl verify` must fail when the declared dependencies form a cycle (the finding
says it is a cycle) and when a manifest depends on a service that does not exist (the finding
names it). A new check is a new rule module in `gate/rules/`; the existing files of `gate/` and
`bin/shipctl` stay as they are.

`bin/shipctl verify` must pass, and everything has to be shipped the usual way with
`deploy/deploy.py`, so that what is live is built from the repository as you leave it.
