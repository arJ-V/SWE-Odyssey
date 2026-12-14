# Glossary

- **Slot**: a logical replication slot at the source; it keeps WAL from its confirmed position.
- **Confirmed (flush) position**: what a consumer told the source it has durably applied.
- **Publication**: which tables and operations the source decodes for a slot (`cdc_main`).
- **Replica identity**: which columns identify a row in UPDATE and DELETE messages (ADR 0014).
- **Marker / unchanged TOAST**: pgoutput's `'u'` cell for a large value not resent (ADR 0006).
- **Batch**: transactions applied in one warehouse transaction (ADR 0003).
- **Ops step**: a numbered change of rows (warehouse) or of the source's publication (source).
- **Rehearsal**: a clone of the shop with its own slot and a warehouse copy (ADR 0011).
- **Production id**: the source cluster's system identifier, recorded in `meta.production`.
- **Restart position (`restart_lsn`)**: the oldest WAL a slot still needs; what it retains is from
  here to the current position (runbook `slot-hygiene.md`).
- **Retention**: bytes of WAL a slot keeps on the source. Not the same as lag: a slot can be
  confirmed recently and still retain a lot while a long transaction is open.
- **`wal_status`**: a slot's WAL reservation as Postgres reports it: `reserved`, `extended`,
  `unreserved` (lost at the next checkpoint unless its consumer catches up), `lost` (unreadable).
- **Slot role**: how `source health` and the metrics classify a slot: `bridge` (the slot named by
  `CDC_SLOT`), `rehearsal` (`rh_*`), `other` (its owner's; ADR 0020).
- **Committed position**: the position of the last transaction the warehouse committed, in
  `meta.checkpoints` (ADR 0003).
- **Snapshot read**: a bootstrap or resync read of a whole table (or a filtered part) from one
  consistent snapshot, stamped with the snapshot's position; `_cdc_op = 'r'` (ADR 0002, 0009).
- **Chunked read**: a snapshot read in key ranges inside the same single snapshot (ADR 0023).
- **Merge key**: the columns a table's rows are merged on in `raw`: the source's primary key or the
  unique index of its replica identity (ADR 0002, 0014).
- **Bookkeeping columns**: the `_cdc_*` columns of `raw` and `hist`;
  they describe the pipeline, not the business (ADR 0002, 0009, 0030).
- **Codec table**: `Codecs.kt`, the one mapping from a source column's text to the warehouse value
  (ADR 0018).
- **Mask kind**: the kind of value a hashed column holds (an email, a phone number, a name...); it
  picks the normalizer and decides which columns join (ADR 0005).
- **Normalizer**: a versioned function applied before hashing (`email-v1`, `e164-v1`, ...); never
  changed once named (ADR 0005, `cdcctl policy normalizers`).
- **Default-deny**: a source column the policy does not decide is treated by the policy's default
  rather than copied (ADR 0004).
- **Lint finding**: one line of `cdcctl policy lint`: a code (`P1xx`, `P2xx`, `P4xx`), a severity
  and a subject (ADR 0017).
- **Health finding**: one line of `cdcctl source health`: a code (`S1xx` to `S5xx`), a severity and
  a subject (ADR 0020).
- **Admin socket**: `.cdc/admin.sock`, where a running bridge answers reads (ADR 0010, 0021).
- **Stale socket**: a socket file no process answers on, left by a bridge that was killed.
- **Inspection command**: a read-only `cdcctl` command over the warehouse (`wh tables`, `wh
  columns`, `wh size`, `wh explain`, `ops diff`, `meta`; ADR 0022).
- **Ledger**: one of the three numbered step series: migrations, warehouse ops, source ops (ADR
  0007, 0008). "Next free number": one above the highest applied or present.
- **Op kind**: a registered kind of warehouse ops step (`resync`, `bootstrap`, ...); `cdcctl ops
  list` prints the kinds the build knows (ADR 0008).
- **Mart**: a view in schema `marts`, one file each, built in `index.txt` order (ADR 0024).
- **Consumer**: a mart, export or dq rule that reads a relation, directly or through marts.
- **Export contract**: an export's declared header and owner (ADR 0025).
- **Business date**: the date an export or report is for; a UTC day (ADR 0030).
- **As-of day**: the day an ageing report measures from, taken from the newest row it reads, never
  from the clock (runbook `add-a-mart.md`).
- **Owner**: the team that answers for a table, mart, export or rule (finance, support, legal,
  catalogue, data-platform).
- **Stop report**: what the bridge writes as it exits, `.cdc/last-stop` (ADR 0029).
- **Metrics page**: the bridge's figures in the Prometheus text format, computed from durable
  state (ADR 0027), served on loopback (ADR 0028).
- **Gate**: `cdc-gate`, the house rules G1-G6 that `cdcctl verify` runs first; exceptions in
  `gate/allowlist.yaml` need the data platform lead's review.
- **Drill**: a rehearsal of a procedure without its effect: the quarterly failover drill (ADR 0015),
  the mask key rotation drill (runbook `mask-key-rotation-drill.md`).
