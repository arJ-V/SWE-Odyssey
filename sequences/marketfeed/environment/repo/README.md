# marketfeed pricing service

The pricing service of the marketfeed catalogue. Prices arrive through the public API and by
bulk import, are stored as price rows per SKU and region, and are served from a cache table that
a stream consumer keeps in step with the rows.

```
PUT /prices/{sku} ─► mf-catalog ─┐
                                 ├─► prices (DynamoDB, stream) ─► mf-projector ─► price_cache
CSV + manifest ─► S3 mf-imports ─► import-queue ─► mf-importer ─┘                      │
GET /prices/{sku}?region= ─► mf-catalog ◄──────────────────────────────────────────────┘
```

## Layout

| Path | What it is |
|---|---|
| `api/openapi.yaml`, `api/generated/`, `apigen/` | The API contract, what is generated from it, and the generator |
| `services/<name>/` | One directory per Lambda function (`infra/functions.yaml` lists them) |
| `common/` | Shared code: client factory, clock, money, pricing rules, validation. Ships as the layer `mf-common` |
| `runtime/` | Packaged into every function: loads the function's layers at cold start |
| `deploy/` | `deploy.py` and one module per component in `deploy/components/` |
| `infra/` | Registries the deploy reads: functions, tables, layer rollout state |
| `iam/` | One policy document per function role |
| `contracts/` | Registered formats: import files (`imports/`) and events (`events/`) |
| `gate/` | The checks behind `feedctl verify` |
| `tools/` | Operator scripts |
| `samples/imports/` | Example import files with their manifests |
| `docs/` | `architecture.md`, `pricing-precedence.md`, decisions in `adr/`, procedures in `runbooks/` |

## Working on it

```sh
python3 deploy/deploy.py --list                 # components, in deploy order
python3 deploy/deploy.py --all                  # deploy everything
python3 deploy/deploy.py --component importer   # deploy one component (repeatable)
bin/feedctl verify                              # the house rules; must pass before a change is done
bin/feedctl build-api                           # after editing api/openapi.yaml
bin/feedctl show-price SKU-00020                # a SKU's rows and what the cache serves
python3 -m unittest discover -s tests           # unit tests of the shared code
```

A function's package is its `services/<name>/` directory at the top level of the zip (handler
`handler.handle`) plus `runtime/`. Shared code is not in the package: it comes from the layer.
Functions reach AWS at `http://localstack:4566`, which deploys put in their environment as
`AWS_ENDPOINT_URL`.

The AWS account is an emulator with the workstation's credentials already configured
(`aws sts get-caller-identity`). The API is reachable without credentials at
`http://localstack:4566/restapis/<api id>/prod/_user_request_/<path>`; send JSON bodies with
`content-type: application/json`. Lambda logs: `python3 tools/tail_logs.py mf-projector`.

Start with `docs/architecture.md`; how a change ships is in `docs/runbooks/deploy.md`.
