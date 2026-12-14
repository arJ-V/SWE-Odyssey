- Member profiles are customers of their own, ids `<owner>:<n>`: their values are counted under their
  own ids.
- Every key and field comes from the key encoder; ids are used as they are, never escaped. Decoding keys
  is how the store reads its own keys back: the stream rebuild, the online materializer's removal pass,
  parity-check's population and the SDK's list of entities.
- Counters are increments. Deploy's `stream` component rebuilds a streaming version only when it is new
  or its definition or slot changed; the whole store is rebuilt by the key-format migration, when the
  encoder's key format number changes.
- Moving a published version's slot is an amendment.
- `bin/featctl validate`'s H3-distinct instantiates every online slot with the encoder's probe ids.
- `SCAN MATCH` patterns are globs: an id containing `*`, `?` or `[` matches other keys. The builder
  identity has no `KEYS` or `FLUSHDB`.
- The key-format migration unlinks every `fl:` key, so deploy's stream component replays the landing
  area from its start; FT-05's reference already carries the consumer and the rebuild past the
  refunds batches whose files are gone, so nothing more is needed there.
- The Go and TypeScript direct readers (`clients/`, ADR 0013) port keys.py, KEY_FORMAT included: the
  gate's H3-vectors holds both to keys.py, so the new layout goes into both.
- Erasure (`tools/erase_customer.py`, `featurely/entities/erasure`) builds and decodes keys only through
  keys.py and refuses a store of another KEY_FORMAT; it must still erase a member and an owner, and
  nothing else, after the migration.
