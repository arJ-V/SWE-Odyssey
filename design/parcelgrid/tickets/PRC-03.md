# PRC-03 · One bad scan stalls a depot

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: incident
- Class: core
- Builds on: PRC-01, PRC-02
- Requires: H3, P1, P2
- Reveals: P1, P2, quarantine path
- Touches: `enricher`, its mapping in `deploy/components/enricher.py`, `quarantine-queue`, `tools/requeue_quarantine.py`

**At the base.** The enricher raises on a record whose payload is not valid JSON or whose
envelope fails the schema. The mapping has no partial-batch setting.

**Request.** A scanner with corrupt firmware sent malformed records and every parcel on the same
shard stopped updating for hours. A record that cannot be processed must not delay any other
record by more than one retry. Malformed records and records that fail validation go to
`quarantine-queue` with the raw data (base64), the reason, and the shard and sequence number.
Records that failed for a transient reason are retried and do not go to quarantine. Processing a
record twice has no extra effect, including starting an exception timer twice. Provide
`tools/requeue_quarantine.py --reason <r>` that puts repaired records back on the stream.

**Reference change.**
- Per-record handling with `batchItemFailures`; mapping updated with the response type and
  bisect-on-error.
- Malformed and invalid records quarantined and acknowledged; transient errors reported as
  failures.
- Writes idempotent by event key; exception execution names already deterministic.
- Requeue tool.

**Checks.**
- A batch of ten with one malformed record: nine parcels updated within 30 s; one quarantine
  message with the stated fields.
- Verifier-injected transient failure on one record (a test parameter makes the first write
  attempt throw): that record is retried and lands; nothing in quarantine.
- Same batch delivered twice: one event item each; one exception execution.
- Mapping reports the partial-batch response type.

**Known-bad.**
- Catch all exceptions and drop the record.
- Return `batchItemFailures` without enabling it on the mapping.
- Quarantine transient failures too.
