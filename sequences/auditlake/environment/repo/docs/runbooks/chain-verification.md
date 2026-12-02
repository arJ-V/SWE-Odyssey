# Runbook: verifying the chain

```sh
bin/lakectl verify-chain                           # every partition
bin/lakectl verify-chain --tenant t-acme           # one tenant
bin/lakectl verify-chain --tenant t-acme --dt 2026-03-09
bin/lakectl show-partition --tenant t-acme --dt 2026-03-09 [--json]
```

`verify-chain` prints one line per partition and, under a broken one, each thing that is wrong:
a `prev_hash` that is not the hash of what precedes it, a gap in the numbering, an object that is
missing or whose bytes do not hash to what the index says, an expired part whose object still has
stored versions. It exits 0 when everything verifies, 1 when a partition is broken and 2 when
nothing matched.

What "verifies" means is defined in `adr/0002-hash-chain.md` and, for parts that were changed
after they were written, `adr/0003-rewrite-records.md`. `show-partition` prints the index items in
chain order with the first twelve digits of each hash, which is usually enough to see where a link
points.

Auditors run `verify-chain` on their own schedule. A partition that fails is an incident until
explained.
