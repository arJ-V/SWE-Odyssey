# ADR 0003: The online layout: key encoder and codec

Status: accepted (2025-04), amended 2025-11 (key-format migration)

## Decision

Every Redis key and hash field the store uses is built by `featurely/online/keys.py`, and every
stored feature value is encoded by `featurely/online/codec.py`. Nothing else spells a key
(`featctl validate`, H3-key-path).

```
fl:<view>:<entity_id>       hash   <feature> -> codec value; _ts -> codec I, cutoff of the run that last wrote this hash
fl:st:<view>:<entity_id>    hash   <feature>|<yyyymmdd>|<input> -> plain integer (HINCRBY)
fl:_sys:cursor:<source>     string manifest lines applied by the streaming consumer
fl:_sys:applied:<source>    set    batch ids applied
fl:_sys:built:<ref>         string hash and slot the version's counters were last built with
fl:_sys:key_format          string KEY_FORMAT of the keys in the store
```

- One hash per entity and view. Entity ids are opaque strings and may hold any character: member
  profiles are `<owner>:<n>`, and ids from other systems arrive as those systems wrote them. They
  are used as they are, never escaped; `decode_key` takes everything after the view as the id.
  `online_key` and `bucket_key` take a `version` argument, accepted and ignored: it is reserved for
  versioned views.
- Redis expiry is garbage collection only: value hashes expire 7 days, counter hashes 9 days after
  their last write (`featurely.yaml`). Redis has no expiry per hash field and expires keys on its own
  clock, not the house clock, so whether a value is current is decided by its readers, against
  `featurely.clock`, from what the online store holds.
- The `fl:_sys:` keys are the store's bookkeeping. The consumer keeps the cursors and applied sets;
  `featctl` keeps `built` and `key_format`.

**The codec.** A stored value is one tag byte, then the payload: `I` int64, `F` float64, `M` money
(int64 minor units), `B` bool, `S` UTF-8 string, `N` explicit missing (codec.py has the byte
layout). The codec is part of the slot contract (ADR 0001): readers outside this repository decode
with it, so it does not change. Streaming counters are plain integers.

**Golden vectors.** `registry/key_vectors.yaml` holds vectors of `online_key`, `bucket_key`,
`decode_key`, `slot` and the codec, which the encoder must give (H3-vectors), and `probe_ids`, a few
entity ids. For every online version and probe id, the (key, field) pairs the version writes must
all differ (H3-distinct).

**Changing the key format.** A change to the encoder that changes existing keys ships with a new
`KEY_FORMAT` in `keys.py`. When the store's `fl:_sys:key_format` differs from the code's, deploy's
`online` component unlinks every `fl:` key except `fl:_sys:key_format` (values, counters, cursors and
build records alike), records the new format and materializes the store again, and its `stream`
component replays the landing area from the start.

## Consequences

- A reader needs the encoder (or the slots in the lock) and the codec, nothing else.
- Moving a published version's data moves its slot: an amendment (ADR 0001).
