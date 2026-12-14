# Tenant exports

An export is a copy of one tenant's library, records and files, that the customer can take away:
when it leaves (offboarding), when it asks for its data, or when it moves to another region. It is
the state machine `ExportMachine`, the function `mv-export` and the bucket `mv-exports`
(deploy/components/export.py). Why it is built this way: docs/adr/0018-export.md.

## Rules

- **One tenant per action.** Every action names one tenant. There is no export of everything and no
  listing across tenants. At most one export of a tenant runs at a time.
- **What the customer sees is what is exported.** Every asset the portal shows the customer, in any
  state, with the attributes the APIs show plus its metadata and checksum, and its files: the
  original, then each rendition kind in `profiles/` whose catalog field the record sets. A deleted
  asset is left out, also when it is deleted while the export runs (each record is read again when
  its page is copied). A restored asset is in the next export.
- **Files are read the way the customer reads them.** Through the delivery API's link for the
  owner's request, never from the buckets directly. A file delivery does not serve yet
  (`409 not_ready`, an asset still rendering) or any more (`410 gone`) is listed under the asset's
  `withheld` and counted in the manifest; any other answer, or a link that does not serve the file,
  stops the export.
- **Complete, or failed.** An export is complete when `manifest.json` exists, and only then can a
  link to it be made. A failed export says why in its status and is never handed over: fix the cause
  and start a new one.
- **Paths follow the key grammar.** Under the export's root each file is at its path in the key
  grammar (`tenants/<tenant>/assets/<asset>/<kind>/<file>`, docs/adr/0002-key-grammar.md), made with
  `common/keys.py` from the key the record names. A record naming a key outside the grammar stops the
  export (`BadName`).
- **The tenant's key.** Everything an export stores, files and bookkeeping alike, is written through
  `common/storage.py`: a tenant with its own key finds its export under that key
  (docs/adr/0010-tenant-keys.md).
- **Exports expire.** Objects under `exports/` expire 21 days after they are written (the bucket's
  lifecycle rule). Hand the link over well before; an expired export is exported again.

## The layout

```
exports/<tenant>/<export_id>/
    status.json            queued, running, complete or failed; counts; the error of a failed one
    manifest.json          written last
    assets/part-0000.jsonl one line per asset: {"asset": {...}, "files": [...], "withheld": [...]}
    tenants/<tenant>/assets/<asset>/<kind>/<file>
```

A file entry is `{"kind", "path", "size", "sha256", "content_type"}`, `path` relative to the root. A
file that two records name is stored once and listed under both. The manifest:

```json
{"format": 1, "tenant_id": "t-devbox", "export_id": "exp-20260601T000000Z-1a2b3c",
 "started_at": 1780272000, "finished_at": 1780272044, "assets": 3, "files": 9, "bytes": 69879,
 "withheld": 0, "parts": [{"path": "assets/part-0000.jsonl", "assets": 3, "size": 4120, "sha256": "..."}]}
```

## Actions

`mv-export` is invoked directly with `{"action": ..., "tenant_id": ...}`. Each answers
`{"ok": true, ...}` or `{"ok": false, "error": "<code>", "message": "..."}`.

```sh
aws lambda invoke --function-name mv-export --cli-binary-format raw-in-base64-out \
    --payload '{"action": "start", "tenant_id": "t-devbox", "reason": "offboarding, ticket 5120"}' /dev/stdout
```

| Action | Takes | Answers |
|---|---|---|
| `"start"` | `tenant_id`, optional `reason` (kept in the status) | `export_id`, `execution` |
| `"status"` | `tenant_id`, `export_id` | the status: `state`, `planned`, `pages`, `assets`, `files`, `bytes`, `withheld`, `error` and `cause` when failed, and the execution's status |
| `"list"` | `tenant_id` | the tenant's exports, newest first (at most 20; `more` counts the rest) |
| `"link"` | `tenant_id`, `export_id` | a link to `manifest.json`, valid one hour; a complete export only |
| `"verify"` | `tenant_id`, `export_id`, optional `deep` | `verified`, and the first problems: each part against the manifest's checksum, each file's size (with `deep`, its SHA-256) |

The machine's own steps are actions of the same function: `"plan"`, `"copy"`, `"seal"` and
`"abandon"` (services/export/tasks.py). They are not for operators: running one by hand leaves the
export's status behind what its files say.

Errors of the operator actions:

| Code | When |
|---|---|
| `bad_request` | A tenant id or export id that cannot name an export; a missing `export_id` |
| `unknown_tenant` | No such tenant |
| `unknown_export` | The tenant has no export with that id |
| `export_running` | The tenant already has an export running |
| `not_complete` | `link` or `verify` of an export without a manifest |
| `unknown_action` | Anything else |

## When an export fails

`status` says `failed`, with `error` and `cause`:

| `error` | Cause | What to do |
|---|---|---|
| `Unreadable` | A link delivery gave did not serve the file (the cause names the asset, the kind and the HTTP status), after retries | Find out why that file cannot be downloaded by its owner either (`tools/download.py`); the export cannot be more complete than delivery |
| `ExportError` | Delivery refused a file the record names (`rendition_not_found`, ...), a tenant that does not exist, a page missing | The record and storage disagree: that is a finding about the asset, not about exports |
| `BadName` | A record names a key outside the grammar, or another tenant's | As above |
| `States.Timeout`, `Lambda.*` | The machine gave up retrying a step | Start the export again |

An execution stopped by hand reads as `failed` in `status` even though its abandon step did not run.

## Capacity

Pages of 25 assets, two pages at a time, each file read through one delivery link. A step's function
runs at most five minutes with 1 GB of memory, which holds the largest original the probe accepts. An
export is light on the catalog (a key-only query, then one read per asset) and does not slow uploads.
