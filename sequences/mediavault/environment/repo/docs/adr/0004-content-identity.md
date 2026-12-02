# ADR 0004: a file is identified by the SHA-256 of its bytes

Status: accepted

## Context

Integrity checks and anything that asks "is this the same file" need an identity for content.
The storage service returns an ETag for every object and it is tempting to use it. It is not a
content hash: for an object assembled from parts it is derived from the parts' digests and
ends in `-<number of parts>`, so the same bytes uploaded in one piece and in parts have
different ETags, and for some encryption settings it is not a digest of the content at all.

## Decision

The identity of an asset's content is the SHA-256 of the original's bytes, lower-case hex,
stored on the asset record as `sha256`. Nothing compares, stores or keys on an ETag.

The one place that handles ETags is multipart completion, where the storage API requires the
ETag of each part to be sent back.

## Enforcement

`mvctl verify`, rule `H4-content-identity`: any use of an ETag outside the multipart code
(`services/presign/multipart.py`, `services/presign/validation.py`, `tools/upload.py`).
