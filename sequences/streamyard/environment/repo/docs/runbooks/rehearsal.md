# Runbook: rehearsing a release

`bin/streamctl deploy --rehearse <ref>`:

1. creates a sandbox (ADR 0006): a copy of the database template and of every production topic and
   group's offsets;
2. deploys `<ref>` (normally the release that is deployed now) into it, all components;
3. deploys the working tree on top.

The sandbox stays for inspection; the command prints how to point a shell at it and how to drop it.
Run the new consumers there (`SY_NAMESPACE=sbxN PGDATABASE=sy_sbx_N bin/streamctl up`) and compare
with `verify-sink`.

A rehearsal copies Kafka as it is at the moment of the copy. If someone moved a production group's
offsets by hand, the copy shows that too.
