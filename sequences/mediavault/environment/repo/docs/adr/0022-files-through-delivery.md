# ADR 0022: other features read an asset's files through the delivery API

Status: accepted

## Context

The delivery API (`services/deliver`, ADR 0006 for its grants) decides four things about a file
before anyone gets it: whether the asset may be delivered at all (its state), which file a kind
means for this asset (the record's catalog field, through the registry of ADR 0001), where that file
is (the bucket from the profile, the key from the record), and what content type it is served with
(the profile's).

The first features built on top of delivery each wanted the bytes, and the quickest way to bytes is
`s3:GetObject`. A copy of those four decisions in each feature drifts: one export script
kept its own list of kinds and left out the newest; another served the original under the content
type the client had claimed at upload. Each such feature also needs its own grant on every
content bucket and on every key a tenant may bring (ADR 0010), and the grants of ADR 0006 grow with
each.

## Decision

A feature that hands an asset's file to someone, or copies it, asks the delivery function for it as
the asset's owner would and follows the link it gets.

- The edge cache (`services/edge/origin.py`), share links (`services/shares/origin.py`) and tenant
  exports (`services/export/fetch.py`) invoke `mv-deliver` with an API Gateway event carrying the
  tenant, and pass on or follow its answer. A non-`200` answer is the answer: shares pass it to the
  partner, the edge keeps the negative ones briefly (`services/edge/policy.py`), exports withhold the
  file and say so.
- Their roles (`iam/mv-edge-role.json`, `iam/mv-shares-role.json`, `iam/mv-export-role.json`) hold
  `lambda:InvokeFunction` on `mv-deliver` and no grant on `mv-ingest`, `mv-renditions` or any key.
- Bytes read this way are hashed while they are read (ADR 0004); nothing compares a storage checksum.

**Exception: media analysis.** `mv-analyze` reads the first bytes of an original and a fixed amount
after them with one ranged GET (`services/analyze/source.py`). A delivery link would do, but analysis
is not a download: it needs a byte range and no content type, and a link per analysis would be signed
for nothing. Its role (`iam/mv-analyze-role.json`) holds `s3:GetObject` on originals only, with the
key grants of ADR 0006 and ADR 0010, and the source module reads the record's `original_key` as
stored. A second feature that wants raw bytes gets its own decision, not a share of this exception.

## Consequences

A change to what delivery serves (a kind retired, a new kind, a state that may no longer be
delivered, a file that moves) reaches exports, shares and the edge without a change to them, and
their tests run against the real delivery handler (`tests/edge/`, `tests/shares/`) so that this stays
true.

Each file costs one more Lambda invocation. For exports that is small next to the copy; for the edge
it is the miss path only.

Delivery's link lifetime bounds what the others can do with a link: the edge never keeps an answer
longer than its links stay valid, and an export reads a file as soon as it has its link.

## Enforcement

Review, and the roles' tests: `tests/edge/test_component.py`, `tests/shares/test_component.py` and
`tests/export/test_component.py` compare each role with the calls its code makes, so a content-bucket
grant without a call (or a call without a grant) fails.
