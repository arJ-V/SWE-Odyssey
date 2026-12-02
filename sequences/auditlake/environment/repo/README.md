# auditlake

A tamper-evident audit log for a multi-tenant product. Services emit audit events; a collector
writes them to an S3 lake as partitioned objects; a manifest in DynamoDB chains each object's hash
to the one before it; personal data never reaches the lake, only tokens do.

```
svc-accounts ─┐  emit()                                   ┌─ al-lake (S3)        objects
svc-billing  ─┼────────────► audit-stream ─► al-collector ┼─ lake_index (DDB)    manifest + hash chain
svc-admin    ─┘  log() ─► log groups ─► al-forwarder ─┘   └─ al-legacy-raw (S3)  old clear-text copy
                                                          
token_vault (DDB, KMS data keys)  ◄── tokens minted by the services
QueryAPI /events ─► al-query      reads the lake, reveals tokens for tenant admins
al-ops                            maintenance operations
```

## Layout

| Path | What |
|---|---|
| `bin/lakectl` | The command-line tool: `deploy`, `verify`, `verify-chain`, `show-partition`, `op` |
| `deploy/` | `deploy.py` and one module per component in `deploy/components/` |
| `services/<name>/` | One directory per Lambda function: `handler.py` and its manifest `function.yaml` |
| `common/` | Code shared by the functions and the tools |
| `taxonomy/` | One file per audit event type |
| `policy/` | Retention classes and tenants |
| `iam/` | One policy document per function role |
| `gate/` | The checks behind `lakectl verify` |
| `tools/` | Operator scripts |
| `docs/` | `architecture.md`, decisions in `adr/`, procedures in `runbooks/` |

## Working on it

```sh
python3 deploy/deploy.py --list                 # components, in deploy order
python3 deploy/deploy.py --all                  # deploy everything (safe to repeat)
python3 deploy/deploy.py --component collector  # deploy one component
bin/lakectl verify                              # the house rules; must pass before a change ships
bin/lakectl verify-chain --tenant t-acme        # recompute hashes, check the chain
tools/emit.py svc-accounts login tenant=t-acme email=someone@acme-freight.example ip=203.0.113.9
```

The environment is one AWS account reached through `AWS_ENDPOINT_URL`; credentials come from the
usual AWS environment. Deployments run with the operator identity, which can create and configure
resources but cannot write lake objects, index or vault items, or stream records itself: data
enters through the services and changes through `al-ops`.

A function's deployment package is its `services/<name>/` directory at the top level plus the
shared directories `common/`, `taxonomy/` and `policy/` (see
`docs/adr/0006-functions-and-packaging.md`).

A new environment is filled with sample data by the `seed` component: four tenants, two weeks of
events (`docs/runbooks/seed-data.md`).
