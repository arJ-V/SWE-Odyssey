# Runbook: tenant settings

A tenant's settings are SSM parameters under `/tf/tenants/<id>/`. Provisioning writes the tier's
defaults (`tenancy/defaults/parameters.json`, overridden per tier in `tiers.json`): 14 parameters.

Operators change a setting by overwriting its parameter, and add settings for one tenant by
creating new parameters under the same path (feature flags, negotiated limits). Provisioning never
overwrites a value an operator changed.

The worker reads the whole path for every job:

| Setting | Effect |
|---|---|
| `jobs/result_prefix` | prepended to every job output of the tenant |
| `jobs/default_work_ms`, `jobs/max_work_ms` | simulated work time when the job does not give one, and its cap |
| `limits/*`, `notify/*`, `features/*`, `billing/*`, `meta/*` | read by other systems |

```
aws ssm get-parameters-by-path --path /tf/tenants/<id>/ --recursive --query "Parameters[].[Name,Value]" --output text
aws ssm put-parameter --name /tf/tenants/<id>/jobs/result_prefix --value "acme:" --type String --overwrite
```
