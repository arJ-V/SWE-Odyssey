# mediavault

A multi-tenant media library. Clients upload originals to object storage; a pipeline probes each
upload, renders derived files ("renditions") by profile, and hands out time-limited download
links. Everything runs on AWS services: S3, SQS, Lambda, Step Functions, DynamoDB, API Gateway
and KMS.

## Layout

```
bin/mvctl               the command-line tool: deploy, verify, tenants, ls, show-asset, rerender, ops, dev
deploy/                 deploy.py, the shared helpers (support.py), one module per component,
                        and releases/: the release steps (docs/adr/0011-release-steps.md)
services/<name>/        one directory per Lambda function
common/                 code shared by the functions and the tools
profiles/               one file per rendition kind
statemachines/          the rendition machine's definition
iam/                    one policy document per role
gate/                   the verify gate's settings (the gate is a compiled tool; gate/README.md)
tools/                  operator scripts (upload, download, queues, replay, drill, tenants)
docs/                   architecture, API, data model, ADRs (docs/adr), runbooks (docs/runbooks)
tests/                  unit tests (python3 -m unittest discover tests)
```

## Working on it

```sh
python3 deploy/deploy.py --list                 # the components, in deploy order
python3 deploy/deploy.py --all                  # deploy everything (idempotent)
python3 deploy/deploy.py --component render     # deploy one component
bin/mvctl verify                                # the house rules; must pass before a change ships
bin/mvctl tenants list                          # tenants, their plans, quotas and assets
bin/mvctl ls --tenant <tenant> --state ready     # a tenant's assets
bin/mvctl show-asset --asset <id>               # an asset's catalog record and executions
bin/mvctl dev seed                              # a development tenant, t-devbox, to upload to
python3 tools/upload.py --tenant t-devbox --random 20000 --name clip.mov --content-type video/quicktime --wait
python3 tools/download.py --tenant t-devbox --asset <id> --kind preview
```

The environment is production: the tenants, their libraries and their settings are real
customers' data. Try changes on a development tenant (`mvctl dev seed`), and change what is
stored for customers only through release steps (docs/adr/0011-release-steps.md).

The AWS endpoint and credentials come from the environment (`AWS_ENDPOINT_URL`,
`AWS_SHARED_CREDENTIALS_FILE`). The workstation identity can deploy and read everything; it
cannot write catalog items, write or delete objects in the ingest and rendition buckets, or
invoke the pipeline's functions directly. Use the upload flow and `mvctl` instead.

Code reaches the account only through `deploy/deploy.py`: a function runs what its component
packaged from this repository. A function's package is its `services/<name>/` directory at the
top level (so the handler is `handler.handler`) plus the shared directories `common/` and
`profiles/` under their own names (`support.SHARED_DIRS`). A change to `common/` therefore
reaches a function only when that function's component is deployed again.

## Where to read more

- `docs/architecture.md`: the components and how an upload flows through them
- `docs/api.md` and `docs/api-reference/`: the REST APIs, route by route
- `docs/data-model.md`: the catalog records
- `docs/renditions.md`: the rendition kinds
- `docs/adr/`: the decisions behind the house rules that `mvctl verify` enforces
- `docs/runbooks/`: operating procedures
