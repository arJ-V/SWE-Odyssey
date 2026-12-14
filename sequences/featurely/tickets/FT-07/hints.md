- A feature's versions share its view, and a streaming counter's field is `<feature>|<yyyymmdd>|<input>`
  whatever the version. Every key comes from the key encoder, whose builders take a version and, so far,
  ignore it.
- `bin/featctl validate`'s H3-distinct checks that no two online versions write the same key and field,
  over the encoder's probe ids.
- The lock records each published version's slot, and deploy refuses a version whose slot no longer
  matches its latest record: moving version 1's keys moves its slot (an amendment). A change of meaning
  is a new version with its own entry (`bin/featctl publish`), never an amendment.
- Deploy's `stream` component builds a new streaming version's counters from the landing area; a
  `--rebuild` recomputes one version and leaves the others alone.
- Refunds may be partial (`amount_minor`); reasons are `item_missing`, `quality`, `late_delivery`,
  `courier_damage`. A cancellation carries its order's amount.
- A `constant` policy needs a `fill_value` of the version's dtype. Consumers outside this repository are
  declared in the registry like Risk's order service.
- Since the refunds service's deploy of 2026-02-26T08:00Z, courier-damage refunds carry
  `reason: damaged_in_transit`; earlier ones keep `courier_damage` (the producer never rewrote them).
  Version 2's window spans both, so the handler and the offline SQL must leave out both values;
  replacing the old value with the new one miscomputes customers with courier-damage refunds on 24-26
  February. c_001288's refunds (`bin/featctl query` of raw.events) are all `damaged_in_transit`.
- The deploy was canaried the day before on one of the refunds service's two hosts, whose build spelt
  courier damage `damaged_in_delivery` (25 February 08:00Z to 26 February 08:00Z, about half that day's
  courier-damage refunds); leave it out too. The same deploy added `damaged_at_store`, carved out of
  `quality`: damage while the store picks the order, not courier damage, so it counts. Group the
  refunds by reason and day (or `bin/featctl contracts report --source refunds`) to see every value.
- The Go and TypeScript direct readers (`clients/`, ADR 0013) port keys.py: the gate's H3-vectors holds
  both to keys.py's slots, keys and decoding, so version 2's counter keys go into both.
