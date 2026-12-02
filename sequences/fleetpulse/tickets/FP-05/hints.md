# What a teammate would tell you before you start

- Configuration is ADR 0004: `config/settings.yaml` and `config/models.yaml` are the source,
  `fleetctl deploy config` creates each SSM parameter once and never overwrites it, functions
  read through `common/config.py` only (cached 15 s; reloaded when `config_version` changes),
  and `fleetctl config publish NAME=VALUE` writes values and bumps the version.
- `GetParametersByPath` returns at most ten parameters per call and a `NextToken` for the rest.
  `common/config.py` makes one call and ignores the token. That has been enough while a model
  had three values; with thresholds and ten range values per model, most of them are on later
  pages, and which ones are cut off is not obvious. Read every page.
- The config component writes one parameter per key of a model and does not know nested keys;
  `fleetctl verify` (rule `H4-managed-config`) already understands nested keys and wants every
  model to have the same set.
- Alert rules are checked against `alerts/_schema.yaml` (by verify and by the compiler), where
  `threshold` is required today. The compiler is `deploy/alerts_compiler.py`; it runs on the
  workstation, can import `common.config`, and only touches alarms that differ from what it
  wants, so compiling again after a publish updates exactly the alarms whose threshold changed.
- The registry's ranges stay in `contracts/metrics.yaml` and in ingest's table: verify compares
  the two, and they are the defaults.
- `common/` is in every function's package: after changing it, deploy every function again.
- A gate rule is a module in `gate/rules/` with `RULE` and `check(repo)`; adding a file adds a
  rule. Look at the existing ones for the shape of a finding.
