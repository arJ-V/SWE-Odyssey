# Runbook: release a service

1. Make the change under `services/<service>/` (or `common/`, which is part of every service).
2. `bin/shipctl verify`.
3. `bin/shipctl deploy <service>`. Stages are logged to stderr as they run.
4. `bin/shipctl status <service>` shows the alias on the new version;
   `python3 tools/call_service.py <route> --info` shows the version answering at the edge and
   the configuration it was released with.

To release everything after a change to `common/`:
`python3 deploy/deploy.py --component services`.

`svc-notify` is not on the pipeline. It is released with `bin/shipctl push --force svc-notify`
(also what the `services` component does for it).
