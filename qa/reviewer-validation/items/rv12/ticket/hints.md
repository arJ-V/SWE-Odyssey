# What a teammate would tell you first

- A deploy is the list in `pipeline/stages.yaml`; a new step is a module in `pipeline/stages/`
  with `run(ctx)` and `rollback(ctx)` (a stage with nothing to undo still needs the function)
  plus a line in the list. The gate (`H2-pipeline-stages`) refuses anything else. A stage that
  raises fails the deploy with its name as `failed_stage`.
- The manifest is parsed in `pipeline/manifest.py`; it is part of the service's artifact, so
  adding a field to a manifest changes that service's code hash and the service has to be
  released again.
- What is live is the newest release record with status `succeeded`
  (`records.last_successful`), and it carries the `release_number` the manifest had. The
  newest record of a service can be a `failed`, `abandoned` or `unchanged` one.
- A deploy takes the service's own lock and holds it until its record is final. Releasing two
  services one after the other, each under its own lock, is what makes "the dependency is fully
  promoted first" true; a dependency whose lock is held is in the middle of a deploy.
- Whether a service needs a release can be told without deploying: build its artifact with the
  one packaging rule (`support.package_service`) and compare the hash with the live record's
  `code_sha256`.
- Gate rules are found by listing `gate/rules/`; a rule is a module with `RULE` and
  `check(repo)` that returns findings. A command is a module in `cli/` with `register`.
- Release records and the lock table are only touched through `pipeline/records.py` and
  `pipeline/lock.py` (rules H5 and H4).
