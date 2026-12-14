# Search

Search lets a tenant find its assets by the words in their names and metadata. It is the function
`mv-indexer`, the table `search_index`, a consumer on the `assets` table's stream, and the route
`GET /search` on the PortalAPI. Why it is built this way: docs/adr/0016-search.md.

## The route

```
GET /search?q=<text>[&media=video|image|audio][&state=<state>][&has=<kind>]
           [&sort=relevance|newest][&prefix=true|false][&limit=1..100][&cursor=...]
X-Tenant-Id: <tenant>
```

| Parameter | Meaning |
|---|---|
| `q` | Required, at most 200 characters. Cut into terms like a record (services/indexer/terms.py): letters and digits, lower case, accents off, words of one letter and common words (`the`, `of`, ...) left out; at most 8 terms count |
| `prefix` | Default `true`: the last term also matches the start of a longer term, so a search box can search as the user types |
| `media`, `state` | Only assets of this media type, or in this state (any state the portal shows) |
| `has` | Only assets that have a file of this rendition kind; the kind must be in service (`profiles/`) |
| `sort` | `relevance` (default): best match first, then newest; `newest`: by creation time |
| `limit`, `cursor` | A page of results, and the `next` of the previous page to go on; a cursor works only with the query and filters it came from |

Answer, `200`:

```json
{"query": "harbour sun", "terms": ["harbour", "sun"],
 "results": [{"asset_id": "ast-...", "name": "Harbour_Sunrise.mov", "media_type": "video",
              "content_type": "video/quicktime", "state": "ready", "kinds": ["preview", "waveform"],
              "created_at": 1780272000, "updated_at": 1780272060, "score": 16}],
 "total": 1, "complete": true, "next": null}
```

An asset matches when it has every term. `score` is the sum, over the query's terms, of where each
matched best: 8 in the file name, 4 in a metadata value, 2 in a metadata key's name, 1 in the media
or content type. A search reads the tenant's documents in the index, at most 20,000; `complete` is
`false` for a tenant that has more: the results are right but there may be more, and `total`
counts what was read. `stats` says whether a tenant is past it (`searchable_in_full`).

Errors:

| Status | Code | When |
|---|---|---|
| 400 | `bad_query` | `q` missing, too long or without a word to search for; a parameter out of range |
| 400 | `unknown_kind` | `has` names a kind that is not in service |
| 400 | `bad_cursor` | a cursor that this route did not give, or gave for another query |
| 401 | `tenant_required` | no `X-Tenant-Id` |
| 404 | `no_route` | another method or path on this function |
| 500 | `internal` | anything else; the message carries the request id to look for in the function's log |

Answers are `Cache-Control: private, no-store`.

## How fresh it is

The index follows the catalog's stream and usually lags it by a second or two. What a record says
is what search shows once the stream has delivered the change: an asset's state, its file name,
which renditions it has. A deleted asset leaves the index when its record changes to `deleted`,
and comes back when it is restored.

Records that were stored before search was deployed in an environment are indexed when they next
change. To index a tenant's whole library at once, run `reindex` for it (below). The deploy never
does this by itself.

## Operator actions

`mv-indexer` takes operator actions when invoked directly. Each works on one tenant and answers
`{"ok": true, ...}` or `{"ok": false, "error": ..., "message": ...}`:

```sh
aws lambda invoke --function-name mv-indexer --cli-binary-format raw-in-base64-out \
    --payload '{"action": "stats", "tenant_id": "t-devbox"}' /dev/stdout
```

| Payload | What it does |
|---|---|
| `{"action": "stats", "tenant_id": ...}` | documents, the terms they hold, documents whose record was larger than the caps (`truncated`), and whether one search reads them all (`searchable_in_full`) |
| `{"action": "check", "tenant_id": ..., "cursor": ...}` | compares a page of the tenant's catalog (100 records) with the index: `missing` (shown, not indexed), `extra` (indexed, but hidden), `stale` (indexed from an older state of the record), with up to 20 ids each; on a tenant that fits one page also `gone` (documents of records that no longer exist). `next` continues |
| `{"action": "reindex", "tenant_id": ..., "asset_id": ...}` | makes the index agree with one record; without `asset_id`, walks the tenant's catalog and does it for every record, for at most 20 seconds per call, answering `outcomes` and `next` to continue |

Rules:

- `reindex` is the repair for anything `check` reports. It reads the catalog and writes only the
  index; it is safe to run at any time and as often as needed.
- Nothing here changes a record. A problem that `reindex` does not fix is in the record, not the
  index.
- Run actions against development tenants freely. On a customer's tenant, `stats` and `check` are
  reads; `reindex` writes only derived data, and is run when `check` shows a reason to.

## When search is wrong

| Symptom | Look at | Then |
|---|---|---|
| A new upload is not found after a minute | the function's log: lines `{"indexer": {...}, "retry": true}` mean a batch is being retried | the log line before it names the asset and the error; once fixed the stream catches up by itself |
| An asset is found under words it no longer has | `check`: `stale` | `reindex` the asset |
| A deleted asset is still found | `check`: `extra` | `reindex` the asset; if its record is not `deleted`, the delete did not happen |
| `complete: false` | `stats`: `searchable_in_full` is false | the tenant has more documents than one search reads; results come from the first 20,000 by asset id. This is the signal to revisit docs/adr/0016-search.md |
| The stream's consumer is not running | `aws lambda list-event-source-mappings --function-name mv-indexer` | deploy the `indexer` component again: it reattaches the function to the table's current stream |

## Changing search

- Terms, their caps and their weights are in services/indexer/terms.py; the index is cut and
  searched with the same function. A change to how text is cut needs every affected tenant
  reindexed.
- A new filter is an attribute of the document (services/indexer/documents.py) and a parameter here.
  Documents only keep short attributes: nothing that grows with the record.
- The function never names a rendition kind; kinds come from `profiles/` (ADR 0001).
