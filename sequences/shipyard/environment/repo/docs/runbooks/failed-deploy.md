# Runbook: a deploy failed

`shipctl deploy` prints the stage that failed and the error; `shipctl history <service>` shows
the same from the release record (`failed_stage`, `error`, and per-stage details in `stages`).

| Failed at | Usual cause | What to check |
|---|---|---|
| `build` | the service directory does not package | run `bin/shipctl verify` |
| `publish` | a declared configuration key has no value in this environment | the error names the keys; see `change-configuration.md` |
| `health` | the new build does not answer its health check | the error carries the service's `problems` list; `aws logs tail /aws/lambda/<service> --since 10m` |
| `shift` | the alias could not be moved | `shipctl status <service>` |

A failed deploy leaves the alias where it was. Fix the cause and deploy again; there is no
"resume".
