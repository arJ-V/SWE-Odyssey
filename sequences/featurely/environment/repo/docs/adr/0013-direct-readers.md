# ADR 0013: Direct readers in Go and TypeScript

Status: accepted (2026-01)

## Context

Two readers of the online store do not run Python. Risk's order service (Go, its own repository)
reads customer values on every order, inside a 20 ms budget, straight from Redis at the slots the
lock records (ADR 0001); and dispatch's board web page, a Node service in front of the board,
wanted the zone counters without a round trip through `bin/featctl run ops_board`.

Both used to carry their own copy of the key layout. Risk's was a dozen lines written in 2025 from
ADR 0003's table; when Risk's refund features moved to a view of their own, their copy was the thing
nobody remembered, and the review that caught it did so by luck. The board page's was a regular
expression. Neither was tested against anything the store's encoder produced.

## Decision

**The readers live here, beside the encoder they mirror.** `clients/go/featread` (Go 1.24, standard
library only) and `clients/ts/featread` (TypeScript run by Node 22 as it is, no build, no
dependencies) are this repository's code. Risk vendors `clients/go/featread` into its service by
release tag; the board page imports `clients/ts/featread`. Each has:

- `keys`: a line-for-line port of `featurely/online/keys.py`: `online_key`, `bucket_key`,
  `state_key`, the value, cutoff and counter fields, `decode_key`, `view_patterns`, `slot`,
  `KEY_FORMAT`, and the glob escaping of ids that erasure uses (ADR 0012);
- `codec`: a port of `featurely/online/codec.py`, decode and encode;
- a catalog of the versions the service reads, from `bin/featctl registry show REF --json`;
- a reader: values at each version's slot, a small Redis client (RESP2, pipelined; HMGET, GET and
  SCAN only), and a vectors program for the gate.

**keys.py stays the layout.** The ports follow it, quirks included: an id is used as it is, and the
ports decode a key exactly as `decode_key` does, whatever that reads from an id holding `:`. A port
that is "more correct" than keys.py reads a different store.

**Keeping the three in step: H3-vectors runs all three.** `bin/featctl validate` hands each port's
vectors program (`clients/go/featread/cmd/featread-vectors`, `clients/ts/featread/src/vectors.ts`)
one request and compares the answers with:

- the golden vectors of `registry/key_vectors.yaml`, as it compares keys.py's;
- what keys.py itself gives for every version's slot, every online version's key of every probe id,
  the decoding of each of those keys, and `KEY_FORMAT`.

So a change to keys.py that changes a key, a field, a slot or what `decode_key` reads fails the gate
until both ports say the same, and the commit that changes the layout changes all three. The gate
runs the release's pinned Go and Node (`/opt/go`, `/opt/node` on workstations and batch hosts).
Each port also has its own unit tests: `go test ./...` in `clients/go/featread`, `npm test` (or
`node --test "test/*.test.ts"`) in `clients/ts/featread`.

**What a service ships.** Its build runs `bin/featctl registry show REF --json` for every ref the
service declares in `registry/consumers.yaml` (`risk_order_service`, `ops_board_web`) against the
release it pins, and ships the documents with the binary. At start the reader:

- refuses a catalog whose locked slot its encoder would not build (`SlotError` /
  `SlotMismatchError`): the port is older or newer than the release the catalog came from;
- refuses a streaming version whose aggregation it does not implement (`sum` today) or whose window
  is not whole days;
- checks the store's `fl:_sys:key_format` against its `KEY_FORMAT` (`CheckKeyFormat`), and the
  service refuses to serve on a mismatch, as erasure does (ADR 0012).

**What the readers return.** For a batch version, the decoded value at the slot's value part and the
cutoff at its cutoff part. For a streaming version, its counters summed over the inputs and the whole
UTC days of its window up to the house clock (`FEATURELY_NOW` when set), with the days used. And for
every value, whether anything was stored and the version's `missing_value_policy`.

**What they do not do.**

- *Fill.* A missing value comes back missing. `featurely/policy.py` is the only code that fills
  (ADR 0004); a service outside this repository applies its own rule for a missing input and owns it
  (Risk's is in its service's review).
- *Write.* The readers send HMGET, GET and SCAN only. The store's users may not run KEYS
  (docs/runbooks/online-store.md).
- *Read the offline store, the landing area or the registry files.* What a reader knows of a version
  is its catalog document.

## Consequences

- Changing the online layout now touches three implementations, the vectors and, for a published
  version, its amendment (ADR 0001). The gate names each port and each part it disagrees on, so the
  work is mechanical; forgetting it is not possible.
- Risk upgrades `featread` and its catalog together, at a release tag. A deploy that moves a slot
  before Risk upgrades makes Risk's service refuse to start rather than read the wrong field: the
  "heads-up to Risk" of ADR 0001 is still owed.
- A new aggregation in the SDK is not readable by these ports until it is added to them; they refuse
  the version, they never guess.
- `bin/featctl validate` needs Go and Node: the release has them. Elsewhere, point `FEATURELY_GO` and
  `FEATURELY_NODE` at Go 1.24 and Node 22.18 or later.
