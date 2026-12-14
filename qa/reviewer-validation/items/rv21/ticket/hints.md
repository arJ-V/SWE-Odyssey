# Things a teammate would tell you before you start

- KMS binds a ciphertext to the encryption context it was encrypted with: `Decrypt` fails with
  `InvalidCiphertextException` unless exactly the same context is given. That is the whole
  "bound to the account" mechanism; there is no AES library in the functions, so encrypt the
  value with KMS directly.
- The ledger is append-only and has registered writers; the gate reads the role policies. The
  one sanctioned way to change an attribute of an existing entry is a maintenance posting: a
  posting rule with `amends` (the attributes it may set and remove) instead of legs, applied by
  the poster through the ledger write helper's `amend()`, and requested like every posting,
  as a posting request on the queue. A script or a new function with its own role that updates
  entries is exactly what the rule forbids.
- A request on the posting queue must conform to the posting request contract and has an
  identity (`merchant_id`, `client_ref`); the message group is the merchant account. The poster
  has sixty seconds per batch, so a maintenance request should name few entries.
- Removing a field from an event is a new version: a new schema file, its digest and `current`
  in the catalog. Published version files stay untouched; consumers accept the current and the
  previous version.
- A function runs the package it was last deployed with: its handler directory plus the shared
  code and the registries. Every function that uses changed shared code needs its component
  deployed again.
