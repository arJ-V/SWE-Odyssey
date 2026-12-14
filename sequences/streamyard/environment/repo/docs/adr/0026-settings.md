# ADR 0026: Settings

Status: accepted (2026-06). Changelog at the end.

## Context

Processes read a handful of settings: where to listen, where to write files, which namespace to
use. Each was added by whoever needed it, with its own name and its own default, and nobody could
say which settings existed without reading every `main`. Twice a setting was renamed in code and
not in the deployed environment, and the process silently took its default.

## Decision

1. **A setting is an environment variable named `SY_<WHAT>`**, read once at start. Code reads it
   with `os.Getenv`, or with `kafkax.Lookup` when it may also come from the platform's credentials
   file (ADR 0014). An empty value means unset; the default is in the code that reads it, next to
   the read, and is what a workstation needs.
2. **Every setting is listed in `deploy/env/streamyard.env`**, with what it does and who sets it
   (the platform, `streamctl up`, `deploy/services.yaml`, deploy, the workstation).
   `TestEverySettingTheCodeReadsIsDocumented` (`pkg/kafkax`) finds every `SY_` name the code reads
   and fails on one the file does not list.
3. **Values for every process** are the file's `KEY=VALUE` lines, which the deployed environment
   gives to every process it runs. A line with an empty value documents a setting without setting
   it. **Values for one service** go in its entry's `env` in `deploy/services.yaml` (as
   `SY_API_ADDR` does); `streamctl up` passes those, with its own `SY_REPO` and `SY_INSTANCE`
   and the shell's environment. It does not read `deploy/env/streamyard.env`: on a workstation the
   shell is the environment.
4. **No secret is a setting.** Passwords and keys come from the platform (`SY_CREDENTIALS` names the
   file); the settings file and `deploy/services.yaml` never hold one (ADR 0014).
5. **Libpq's and the platform's own names stay theirs.** `PGHOST`, `PGDATABASE`, `KAFKA_BROKERS`,
   `SR_URL` and the like are the platform's credentials, read by `pkg/pg` and `pkg/kafkax`; they
   are not renamed into `SY_` settings and are not listed as ours. `SY_NAMESPACE` with
   `PGDATABASE` is how a shell points at a sandbox (ADR 0006).
6. **Renaming a setting** keeps the old name as a fallback for one release, with a warning in the
   log when it is used, and both names in the file until the old one is removed.

## Consequences

- `deploy/env/streamyard.env` is the one place that says what can be set.
- A setting read only in a test is not listed (the check skips test files); a setting read by a
  tool counts, since tools run in the deployed environment too.

## Changelog

- 2026-06: first version.
- 2026-09: the check in `go test` (point 2).
