# What you need to know about this system

- An event type exists when it has a taxonomy file: its required, optional and personal fields, its
  retention class and whether it belongs to a tenant. Emitting, collecting and the gate all refuse a
  type or field that is not declared; the collector puts such events in quarantine.
- A field that the taxonomy declares personal must be marked as personal where the event is emitted, and
  no other field may be. The value is then replaced by a token before it leaves the service.
- The gate reads the emit calls without running them, so the type has to be written out literally and
  the fields given as keywords. Services do not write to the stream themselves.
- The taxonomy is packaged into every function. A function knows the types that existed when it was last
  deployed, and that holds for the functions that collect and query as much as for those that emit.
- Values can already be revealed with the admin key of the queried tenant, for any declared type.
