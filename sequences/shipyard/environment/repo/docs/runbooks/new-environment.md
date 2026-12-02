# Runbook: bring up a new environment

`python3 deploy/deploy.py --all` on an empty account:

| Order | Component | Creates |
|---|---|---|
| 10 | `artifacts` | bucket `sy-artifacts` |
| 20 | `shared_infra` | stack `sy-base` from `infra/sy-base.json` with `infra/sy-base.params.yaml` |
| 30 | `control` | tables `releases` and `locks` |
| 40 | `events` | rule `sy-release-log` (bus `sy-events` to queue `sy-release-log`) |
| 50 | `config` | SSM parameters and placeholder secrets from `config/` |
| 60 | `services` | roles, functions and each service's first releases |
| 70 | `edge` | `EdgeAPI` from `edge/routes.yaml` |

A service that does not exist yet is created by `tools/seed.py` with the release history in
`tools/seed_history.yaml`: three versions, three release records of kind `import`, and the
`live` alias on the last. Imported versions are published but never invoked by the import.

The shared stack is only ever changed through `infra/`: edit the template or the parameters
file and run the `shared_infra` component.
