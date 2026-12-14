# Runbook: the direct readers

`clients/go/featread` (Risk's order service) and `clients/ts/featread` (dispatch's board web page)
read the online store without the SDK, at the slots the lock records (ADR 0013). They are this
repository's code; the services that use them are not. Consumers: `risk_order_service` and
`ops_board_web` in `registry/consumers.yaml`.

## Running their tests

```
cd clients/go/featread && /opt/go/bin/go test ./...
cd clients/ts/featread && /opt/node/bin/node --test "test/*.test.ts"
bin/featctl validate --rule H3-vectors           # both ports against keys.py and the golden vectors
```

On a laptop without the release's toolchains, any Go 1.24 and Node 22.18 or later will do; set
`FEATURELY_GO` and `FEATURELY_NODE` to their binaries for `validate`.

## When H3-vectors fails

The gate prints one `FAIL H3-vectors  <where>: <what>` line per disagreement (up to a few per port
and part, the rest counted), naming the port, the vector, slot or probe id, and both answers. It
means `featurely/online/keys.py` (or the codec) and a port disagree. The rule (ADR 0013): the
commit that changes the layout changes all three, and the vectors in `registry/key_vectors.yaml` if
a vector's expected answer moved.

1. Read the diff of `keys.py` (or `codec.py`) and find the function whose answer changed.
2. Change the same function in `clients/go/featread/keys/` (or `codec/`) and in
   `clients/ts/featread/src/keys.ts` (or `codec.ts`), line for line. The ports mirror keys.py's
   behaviour exactly, including what looks like a quirk: a port that is "more correct" than keys.py
   reads a different store.
3. Run both ports' unit tests and `validate --rule H3-vectors` until it is clean.
4. If a published version's slot moved, that is an amendment (ADR 0001) and a heads-up to Risk and
   dispatch (below).

A missing toolchain is a finding too: the gate cannot vouch for a port it cannot run.

## Releasing to the services

The services pin a release, not a branch:

- **Risk** vendors `clients/go/featread` into its order service by the repository's release tag,
  with the catalog documents of the refs it declares, made by its build against the featctl release
  it pins: `bin/featctl registry show customer_refunds_90d@1 --json` and so on.
- **The board web page** imports `clients/ts/featread` at a tag and reads `zone_orders_today@1`'s
  catalog document the same way, and the zone directory from the ops board service's `/v1/zones`.

When a change moves a slot, or adds a version a service will read:

1. Merge the change with both ports and the vectors updated (the gate makes this unavoidable).
2. Tag the release and tell Risk and dispatch (`#dispatch-central`) which refs
   and which tag. Say whether the store's key format changes (`KEY_FORMAT`).
3. A service that starts with a catalog its port would not build a slot for refuses to start
   (`SlotError`, `SlotMismatchError`): that is the readers working, not failing. Its owner upgrades
   the port and the catalog together.
4. Deploy the store. If the deploy changes the key format, a reader built for the old one refuses
   to serve (`CheckKeyFormat`) until it is upgraded: schedule the deploy with the services' owners.

## What the readers return, and what they do not

- A batch value and its cutoff, decoded with the codec; a streaming version's counters summed over
  its inputs and window. Each value comes with whether anything was stored and the version's
  `missing_value_policy`.
- They never fill a missing value: the service applies its own rule and owns it (ADR 0004 governs
  this repository's readers, not Risk's service).
- They send `HMGET`, `GET` and `SCAN` only, and never read the offline store, the landing area or
  the registry files.

## Questions from the services

| Question | Answer |
|---|---|
| "featread refuses our catalog" | The catalog came from a featctl release newer or older than the port's tag. Regenerate the catalog with the release the service pins, or upgrade the port |
| "The key format check fails" | The store was migrated (ADR 0003) and the service's port is older. Upgrade it; the store will not go back |
| "A value is missing that the SDK has" | The SDK fills by policy; the reader returns missing. Compare with `bin/featctl run risk_rules --order ...` or `bin/featctl inspect <id>`, which shows what is stored |
| "Can the reader read version X?" | If its aggregation is one the ports implement (`sum` today) and its catalog is from the release the service pins. A new aggregation goes into the SDK and both ports together; until then the ports refuse the version |
