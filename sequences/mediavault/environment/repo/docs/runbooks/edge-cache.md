# The edge cache

The edge answers download-link requests in front of the delivery API and keeps its answers for a
short while. It is the function `mv-edge`, the REST API `EdgeAPI` (stage `prod`), the table
`edge_cache`, and `mv-edge`'s consumer on the `assets` table's stream. Why it is built this way:
docs/adr/0017-edge-cache.md.

## The route

`GET /assets/{id}/renditions/{kind}` with `X-Tenant-Id`, exactly as on the DeliveryAPI
(docs/api.md): the same answers, the same errors, plus:

| Header | Meaning |
|---|---|
| `X-Cache: Hit` | served from the edge's store; `Age` says how old the answer is, and `expires_in` in the body is what is left of its links' validity |
| `X-Cache: Miss` | the delivery API was asked; `Cache-Control: private, max-age=N` when the answer was kept for N seconds |
| `X-Cache: Pass` | a request the edge keeps nothing for (an id or kind that cannot be one), passed to the delivery API |

The edge's own errors: `502` `origin_unavailable` when the delivery function could not be asked
(try again), `404` `no_route`, `401` `tenant_required`, `500` `internal`.

## What it keeps, and for how long

| Delivery's answer | Kept |
|---|---|
| `200` | 120 seconds, and never closer than 60 seconds to the expiry of its links |
| `404` (`not_found`, `unknown_kind`, `rendition_not_found`), `410` | 30 seconds |
| `409` `not_ready`, any other error | not kept |

Everything kept for an asset is purged as soon as its record changes in any way: a state change,
a rendition written, an attribute removed by a release step, the record deleted. The stream
usually delivers a change in a second or two; until then the edge may answer as before the change.

## Operator actions

`mv-edge` takes operator actions when invoked directly. Each answers `{"ok": true, ...}` or
`{"ok": false, "error": ..., "message": ...}`:

```sh
aws lambda invoke --function-name mv-edge --cli-binary-format raw-in-base64-out \
    --payload '{"action": "inspect", "tenant_id": "t-devbox", "asset_id": "ast-..."}' /dev/stdout
```

| Payload | What it does |
|---|---|
| `{"action": "purge", "tenant_id": ..., "asset_id": ..., "reason": ...}` | purge one asset |
| `{"action": "purge", "tenant_id": ..., "reason": ...}` | purge a tenant |
| `{"action": "purge", "kind": ..., "reason": ...}` | purge one kind for every tenant |
| `{"action": "purge", "everything": true, "reason": ...}` | purge everything (it scans the table) |
| `{"action": "inspect", "tenant_id": ..., "asset_id": ...}` | what is kept for an asset: each entry's kind, status, age and remaining freshness, and how long ago each fence over it was set |
| `{"action": "stats", "tenant_id": ...}` | a tenant's fresh entries by kind and status |

Rules:

- A purge says why (`reason`); the reason is kept on the fence it leaves for five minutes.
- Purging is always safe: the next request asks the delivery API again. It is never a fix for a
  wrong answer from the delivery API, which the next request gets again.
- A kind purge does not check that the kind is in service: the kind that needs purging is usually
  the one that was just taken out.
- `inspect` does not show an entry's answer: it holds live links to a tenant's files.

## When the edge is wrong

| Symptom | Look at | Then |
|---|---|---|
| A file that changed is still served by the edge | `inspect` the asset: an entry older than the change? | the record did not change with the file (the change bypassed the pipeline), or the stream is behind: purge the asset, and find out which |
| The edge answers `502` | the function's log: `[edge] origin: ...` | the delivery function's own log says why it failed |
| Purges seem not to happen | `aws lambda list-event-source-mappings --function-name mv-edge` | deploy the `edge` component again: it reattaches the function to the table's current stream |
| Hit rate is low | `stats`: mostly `404`s or few entries | expected for assets that change often; entries live two minutes at most |

## Changing the edge

- What is kept and for how long is services/edge/policy.py; the edge never decides what delivery
  decides, and reads neither the catalog nor the profiles. A new answer of the delivery API is
  passed through unchanged and not kept until the policy says so.
- A new route of the DeliveryAPI is added to EdgeAPI only with an entry in the policy that says
  what of it may be kept.
