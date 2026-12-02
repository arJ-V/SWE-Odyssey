# Runbook: change a service's configuration

Configuration reaches a service only through a release (ADR 0003).

1. Change the value:
   `aws ssm put-parameter --name /shipyard/<service>/prod/config/<key> --value <v> --type String --overwrite`
2. Release the service: `bin/shipctl deploy <service>`.
3. Confirm: `python3 tools/call_service.py <route> --info` shows the value under `config`.

Adding a key: declare it in the service's `release.yaml`, give it a starting value in
`config/parameters.yaml` (`python3 deploy/deploy.py --component config` creates it), read it in
the service through the `cfg` argument, then release.

Rotating a secret: `aws secretsmanager put-secret-value --secret-id shipyard/<service>/<name>
--secret-string <v>`. Containers pick the new value up when they start; release the service to
make every container start again.
