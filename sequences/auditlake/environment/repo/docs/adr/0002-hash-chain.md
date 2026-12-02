# ADR 0002: The index chains the hashes of the parts

Status: accepted

## Context

An audit log has to show that nothing was removed or altered after the fact. Object versioning
alone does not: whoever can write the bucket can replace an object and nobody would look.

## Decision

Every part's index item records `sha256`, the SHA-256 of the object's bytes as written, and
`prev_hash`, the `sha256` of the part before it in the same partition. The first part of a
partition has `prev_hash` of 64 zeros. Part numbers have no gaps.

A partition **verifies** when

1. its parts are numbered 1, 2, 3, ... and each `prev_hash` equals the `sha256` of the previous
   part **as that part was first written**;
2. every part's stored object hashes to the hash the index expects for it. For a part that was
   never changed that is its `sha256`. For a part with records (`adr/0003-rewrite-records.md`) it is
   the `sha256` of its newest record, and the records themselves link back, one to the next, to the
   part's original `sha256`.

`lakectl verify-chain [--tenant T] [--dt DATE]` recomputes the hashes from the objects and checks
all of this (`common/chain.py`). It reads only; it exits 1 when any partition is broken and
prints which link or object is wrong.

Index items are written once and never updated or deleted. A writer claims its sort key; it does
not overwrite one.

## Consequences

- The bytes of an object must be reproducible from its events, so `common/codec.py` fixes the
  line format, the ordering and the gzip parameters.
- A chain is per partition. Nothing links one date to the next.
- Because links point at original hashes, changing the content of an early part does not
  invalidate the parts after it, provided the change is recorded as `adr/0003` requires.
