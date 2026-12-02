# Renditions

A rendition is a file derived from an original. Each kind is declared by a profile in
`profiles/` (ADR 0001) and written by a handler in `services/render/handlers.py`.

| Kind | Applies to | Delivered as | Stored in |
|---|---|---|---|
| `thumb_small` | video, image | `image/jpeg` | `mv-legacy-thumbs` |
| `preview` | video, image | `image/webp` | `mv-renditions` |
| `waveform` | audio, video | `application/json` | `mv-renditions` |

## Simulated rendering

This environment does not transcode media. A handler receives the first 4096 bytes of the
original, the asset record and the profile's `params`, and returns bytes that stand in for the
real output:

- `thumb_small`: `MVT1` followed by the first `max_bytes` bytes, each XORed with `0x5A`.
- `preview`: `MVP1` followed by the first `max_bytes` bytes in reverse order.
- `waveform`: a JSON object with the asset id, its duration and `points` sample values.

A handler that cannot produce its output raises; it never writes a partial file.

Files of the seed library were written by the importer, not by these handlers; their content
starts with `MVSEED:<kind>:<asset id>`.

## Profile fields

| Field | Meaning |
|---|---|
| `kind` | The rendition kind; equals the file name |
| `handler` | Function in `services/render/handlers.py` that produces the bytes |
| `catalog_field` | Attribute of the asset record that holds the rendition's key |
| `content_type` | The type the rendition is delivered with |
| `retention` | Retention class: `standard`, `short` or `legacy`; written on the object as the tag `mv-retention` |
| `applies_to` | Media types the kind is rendered for |
| `filename` | File name of the rendition object |
| `bucket` | Only when the rendition is not stored in `mv-renditions` |
| `params` | Options for the handler |
