- The contract's versions are files, one per registered version (`schemas/orders.v2-value/vN.avsc`),
  locked in `schemas/registry.lock`; `streamctl gen` regenerates `gen/avro/` and the lock, and the
  release's deploy registers the versions the registry lacks, in order.
- The subject is FULL compatible in the registry. Under FULL an enum can gain a symbol only when
  the version before it already gives the enum a default (an older reader maps unknown symbols to
  it): so `SCHEDULED` takes two versions, first the enum's `"default"`, then the symbol. Every new
  field needs a default too.
- Consumers decode through `codec.Reader` with the generated reader (the latest file), which
  resolves every writer version; the orders sink maps the decoded order to rows
  (`internal/orders`).
- Schema changes are migrations; the finance export (`internal/finance`) and the API
  (`internal/api`, `internal/orders`) read the tables.
- A sandbox (`streamctl sandbox create`) lets you register, produce (`streamctl produce`) and run
  `sy-orders` against copies of the deployed topics.
