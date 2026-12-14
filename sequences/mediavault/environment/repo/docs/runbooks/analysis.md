# Media analysis

Customers ask the portal where a video's scenes change and how loud a recording is: editors use
the scenes to place chapter marks, and loudness to level a programme before it goes on air. That is
the function `mv-analyze` (services/analyze), its store, the table `analysis`
(common/analysis_store.py), and two routes it adds to the PortalAPI (deploy/components/analyze.py).

## Rules

- **On request, one asset at a time.** An asset is analysed when its owner asks (`POST
  /assets/{id}/analysis`) or an operator does (`analyze`, below). Nothing analyses a library in bulk,
  and nothing should: every analysis reads an original, and reading a whole library competes with
  rendering for the same storage.
- **The record is the probe's.** Analysis reads the asset's record and its original and writes only
  its own table. It never changes a state, a duration, a frame size or anything else the probe
  recorded, and never asks the probe to look again: a `ready` asset stays exactly as the pipeline left
  it. A result that disagrees with the record is a finding about the analysis.
- **The container header decides.** Media is simulated: an original is a container header
  (common/container.py) and a payload. Analysis takes the media type, duration and frame size from
  the header and treats the first megabyte of the payload as the signal. An original whose header
  this system does not read is not analysed (`unsupported_container`).
- **What the portal hides, analysis hides.** A deleted asset's analysis is not shown and cannot be
  made (`404 not_found`); it is kept, and shown again when the asset is restored. Whether an asset is
  shown is read from its record on every request.
- **Per tenant.** Every operator action names one tenant; there is no listing across tenants.

## What is measured

| Analysis | Media | Result |
|---|---|---|
| `scenes` | video | `count` and `scenes`: `{"index", "start_ms", "end_ms", "cut"}` per scene, at most 500 (`truncated` when there were more). `cut` is how different the picture is across the cut, 0 to 1 |
| `loudness` | video, audio | `integrated_lufs`, `range_lu`, `sample_peak_dbfs`, `gain_db` (to `reference_lufs`), `blocks`, `gated_blocks`, `silent` |

Scenes are found by histogram difference between frames every 500 ms: a cut where the difference
reaches the threshold (default 0.35), no scene shorter than two seconds. Loudness is measured as
ITU-R BS.1770 and EBU Tech 3342 describe (400 ms blocks with absolute and relative gates; range from
3 s blocks), on one channel without the K-weighting filter. The modules' docstrings have the details.

## The routes (PortalAPI, `X-Tenant-Id`)

| Route | What |
|---|---|
| `POST /assets/{id}/analysis` | Analyse now. Body (all optional): `{"analyses": ["scenes", "loudness"], "scene_threshold": 0.35, "reference_lufs": -23}`; `200` with the analysis |
| `GET /assets/{id}/analysis` | The stored analysis |

An analysis:

```json
{"asset_id": "ast-...", "status": "current", "analyzer": 1,
 "analyzed_at": 1780272000, "analyzed": "2026-06-01T00:00:00Z",
 "media": {"media_type": "video", "duration_ms": 30000, "frame_width": 1280, "frame_height": 720},
 "settings": {"scene_threshold": 0.35, "reference_lufs": -23.0}, "sampled_bytes": 20000,
 "results": {"scenes": {"count": 2, "scenes": [{"index": 0, "start_ms": 0, "end_ms": 12000},
                                                {"index": 1, "start_ms": 12000, "end_ms": 30000, "cut": 0.91}]},
             "loudness": {"silent": false, "integrated_lufs": -5.5, "range_lu": 0.1, "sample_peak_dbfs": 0.0,
                          "gain_db": -17.5, "reference_lufs": -23.0, "blocks": 297, "gated_blocks": 297}}}
```

`status` is `current`, or `stale` when the analysis was made from another original or by an older
analyzer (`analysis.ANALYZER`); a stale analysis is shown as it was made, and a `POST` makes a
current one.

| Status | Code | When |
|---|---|---|
| 400 | `bad_request` | A body that is not JSON, an unknown field or analysis, a setting out of range |
| 401 | `tenant_required` | No `X-Tenant-Id` |
| 404 | `unknown_tenant` | No such tenant |
| 404 | `not_found` | No such asset for this tenant, or one the portal does not show |
| 404 | `not_analyzed` | `GET` of an asset never analysed |
| 409 | `not_applicable` | An image, or an analysis named for media it does not apply to |
| 409 | `not_ready` | The asset is not `ready` or `partial` |
| 409 | `no_original` | The record names no original |
| 409 | `original_unreadable` | Storage would not hand out the original (the message has storage's error code) |
| 409 | `unsupported_container` | The original's header is not one this system reads, or says another media type |
| 404 | `no_route` | The function was called for a route it does not answer |
| 500 | `internal` | A fault of ours; the message carries the request id |

## Operator actions

`aws lambda invoke --function-name mv-analyze --cli-binary-format raw-in-base64-out --payload '<json>' out.json`

| Payload | What |
|---|---|
| `{"action": "analyze", "tenant_id": "<t>", "asset_id": "<a>"}` | Analyse one asset (the route's body fields may be added) |
| `{"action": "show", "tenant_id": "<t>", "asset_id": "<a>"}` | Its stored analysis, and the asset's state |
| `{"action": "forget", "tenant_id": "<t>", "asset_id": "<a>"}` | Remove its stored analysis |
| `{"action": "stats", "tenant_id": "<t>"}` | How many items the tenant has, by analyzer |
| `{"action": "prune", "tenant_id": "<t>", "after"?: "<next>"}` | Remove items whose asset record is gone, a page of 100 per call; pass `next` back until it is null |

Errors: `bad_request`, `unknown_tenant`, `not_found`, `not_analyzed`, `unknown_action`, and the
route's 409 codes for `analyze`. The SDK (sdk/python) calls the routes; `tools/tenant_report.py` shows
`stats`.

### A customer says the scenes are wrong

`show` first: `settings` says which threshold made them, `sampled_bytes` how much was read. A
different threshold is the customer's to choose (`POST` with `scene_threshold`). Scenes are spread
over the duration the container header states, which is also the duration the probe recorded.

### After the analyzer changes

Raise `ANALYZER` in services/analyze/analysis.py in the same change. Stored items then read `stale`;
they are made current when their owners ask again. Nothing re-analyses them in bulk.
