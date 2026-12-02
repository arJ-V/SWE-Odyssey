What a teammate who knows this system would tell you before you start:

- The served price is the `price_cache` item, and only the projector writes it. The projector is
  therefore the one place that knows the amount served before and after a change; publish from
  there, by comparing the old and the new item, and nowhere else. An API handler sees writes,
  not changes: the same price again, a scheduled price or a promotion boundary all look wrong
  from there.
- The `prices` stream delivers a row's changes in order, but a batch that failed is delivered
  again from its first record. Make the cache write conditional on what you compared with (a
  version on the item) so that a second pass over the same record neither writes nor publishes.
- Events have house rules (`docs/adr/0007-event-contracts.md`): a contract file
  `contracts/events/<DetailType>.v<N>.json`, publishing only through the shared events module
  with a literal detail type and version, bus `mf-events`, source `mf.pricing`. The bus does not
  keep the order of the entries of one PutEvents call, which is why the shared publisher sends
  one event per call; publish the events of a batch one after the other.
- Promotions start and end through activations: the projector recomputes the SKU at those times
  (after moving the test clock, run `mf-tick` once). That recomputation is where the
  `promotion_start` and `promotion_end` changes are seen.
- An EventBridge rule can put an event's detail on an SQS FIFO queue with a fixed message group.
  A failing consumer of a FIFO queue blocks that message group until the message succeeds, which
  is exactly the ordering a partner needs and exactly what must not be shared between partners.
- The partner sandbox (`docs/runbooks/partner-sandbox.md`) records accepted deliveries per
  partner in arrival order and can be switched down and up with `tools/partner_sandbox.py`.
- A new function needs an entry in `infra/functions.yaml`, a role policy in `iam/`, a handler
  that loads its layers first, and a deploy component. Operators cannot write tables like
  `partners`; data operations go through `mf-dataops`. `deploy.py --all` rolls the shared layer
  out to every function, new ones included.
