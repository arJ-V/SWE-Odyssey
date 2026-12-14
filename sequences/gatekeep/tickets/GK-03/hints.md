- The normalize slot is where the path every later slot sees is decided, and it uses a 2023
  function that decodes every escape and resolves no dot segment.
- The proxy forwards the raw request target, not what the slots decided on; the upstreams decode and
  resolve paths themselves, so only the dev upstream's request log shows what was actually sent.
- ADR 0004's canonical form depends on the route: on a route with `encoded_slash = "pass"` an
  encoded slash stays inside its segment, encoded; everywhere else it is refused. Canonicalizing
  and routing therefore interleave.
- Production's access records (`gatectl traffic --encoded`) show legitimate encoded slashes on one
  more route than the legacy report routes: customers' catalog item numbers contain `/` (t-birch's
  storefront key sends `/t/t-birch/catalog/items/BL%2F4471-A`, t-fjord's ERP key `FJ-22%2F0193`),
  thousands a day, all answered 200 today. Route `catalog` needs `encoded_slash = "pass"`.
- On a pass route the upstream decodes the segment, so a segment that decodes into a `.` or `..`
  component (`..%2F..%2Ft-birch%2Forders%2F9`) must be refused there too (ADR 0004).
- Routes, the tier and its limits, the tenant check and policy all hang off the route the normalize
  slot matches; a dotted path to a bulk export shows its tier only through 429s and audit entries.
- New error codes come from the taxonomy (deployed with config); the slot contract in
  `gateway/stack.toml` lists what each slot may read. Access records keep the canonical path in
  `path` and what the client sent in `raw_target` (ADR 0010).
- The meter (`crates/gk-meter`, ADR 0012) prices a request by the tier on its access record: a
  dotted path to a bulk export that is routed as a file read is billed as a file read.
