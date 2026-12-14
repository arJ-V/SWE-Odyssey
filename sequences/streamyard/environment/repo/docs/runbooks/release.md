# Runbook: a release

A release is an upgrade of the deployed environment from the previous release (ADR 0005).

1. `bin/streamctl verify` is clean, `go test ./...` passes.
2. Rehearse: `bin/streamctl deploy --rehearse <previous release's ref>` makes a sandbox, deploys the
   previous release there, then the tree on top. Read every `deploy:` line: registered versions,
   created topics, migrations, ops steps.
3. New ops steps are numbered after the highest applied step (`bin/streamctl ops list`). A step
   that must run before a migration says `phase: pre`.
4. Deploy: `bin/streamctl deploy --all`.
5. Restart what changed: `bin/streamctl down && bin/streamctl up` (or `--only` the services).
6. Check: `bin/streamctl status`, `bin/streamctl groups list`, the affected `verify-sink` specs.

If the deploy stops half way, fix forward: steps already applied are recorded and will not run
again; a failed step left nothing recorded.
