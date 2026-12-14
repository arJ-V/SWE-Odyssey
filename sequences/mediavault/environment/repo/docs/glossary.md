# Glossary

Words with a precise meaning in this repository, and where each is defined.

| Word | Meaning | Defined in |
|---|---|---|
| asset | One uploaded file and everything derived from it; one item in `assets` | docs/data-model.md |
| audit entry | The record of one console change: operator, reason, time, before and after | ADR 0015 |
| catalog | The tables `assets` and `tenants`; the authority on what exists and where | docs/data-model.md |
| catalog field | The attribute of an asset record that holds a rendition's key, named by the kind's profile | ADR 0001 |
| clause | One named entry of a tenant's contract, worded as agreed; free text | ADR 0009 |
| component | A module in `deploy/components/` that deploys one part of the system; `ORDER` sets when | docs/runbooks/deploy.md |
| container header | The bytes every original starts with: media type, duration, frame size | `common/container.py` |
| content key | `alias/mv-content`, the KMS key of the ingest bucket and of what is not under a tenant's key | ADR 0006 |
| contributor | A component that adds routes to the PortalAPI (`PORTAL_ROUTES`) | ADR 0021 |
| development tenant | A tenant whose id starts with `t-dev`; the place to try things | docs/runbooks/local-dev.md |
| drill | A tag on an original that makes the pipeline fail or wait on purpose | docs/runbooks/drills.md |
| endpoint | A tenant's URL that receives its webhook deliveries, with a signing secret | ADR 0019 |
| event | Something that happened to an asset, announced to a tenant's endpoints (`asset.ready`, ...) | docs/runbooks/webhooks.md |
| export | A tenant's shown assets, records and files, copied with a manifest | ADR 0018 |
| fence | The edge cache's record of a purge; a fill older than the fence is not kept | ADR 0017 |
| gate | The compiled checker behind `bin/mvctl verify`; its rules H1-H7 are stated in the ADRs | gate/README.md |
| hidden | An asset in a state no API shows (`HIDDEN`); answered as if it did not exist | ADR 0026 |
| key grammar | `tenants/<tenant>/assets/<asset_id>/<kind>/<file>`, built only in `common/keys.py` | ADR 0002 |
| kind | A sort of rendition, declared by a profile; `original` is the uploaded file | ADR 0001 |
| manifest | The last file of an export: every part with its SHA-256, and the counts | docs/runbooks/export.md |
| operator action | A function's `{"action": ...}` payload invoked directly, scoped to one tenant | ADR 0023 |
| profile | `profiles/<kind>.yaml`: handler, catalog field, content type, retention of a kind | ADR 0001 |
| quota | `quota_bytes`, the storage a tenant has bought | docs/runbooks/quota-requests.md |
| registry | The kinds in service, read from `profiles/` with `common/profiles.py`, never from a list in code | ADR 0001 |
| release step | `deploy/releases/NNNN_<name>.py`: a change to stored data, run once per environment by the deploy | ADR 0011 |
| rendition | A file derived from an original by a kind's handler | docs/renditions.md |
| retired kind | A kind taken out of service and listed as retired beside the profiles; its name is never reused | ADR 0001 |
| `REVISION` | The number an API component raises to publish its stage again | ADR 0008 |
| share | A time-limited link that lets a partner fetch some of one asset's files | docs/runbooks/shares.md |
| stage | What an API serves (`prod`): a deployment, published on purpose | ADR 0008 |
| state | Where an asset is in its life (`uploaded` ... `ready`); changed only by `transition()` | ADR 0003 |
| tenant | A customer account; the first part of every key and catalog item | docs/data-model.md |
| tenant key | A KMS key a customer brought (`alias/mv-tenant-<name>`); everything it stores is under it | ADR 0010 |
| withheld | A file an export lists but did not copy, because delivery would not serve it | docs/runbooks/export.md |
