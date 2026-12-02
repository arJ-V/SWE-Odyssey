# What you need to know about this system

- Each part's index item carries the hash of the part before it, as first written. A changed part has
  records, and a record's previous hash is the hash of the state of that same part which it replaces. The
  stored object must hash to the newest record.
- Since partitioning by event time a partition can hold late parts: ordinary parts, with the next number,
  that hold earlier events.
- Retention, repartitioning, deduplication and the migration all go through one shared change function.
  A change reads the part, writes the object and then writes its record.
- Index items are claimed with conditional writes, and only one writer can create a given item.
- A kind of record for repairs is already defined in the decision record on changes and understood by the
  chain check: it leaves the object alone and states the corrected links of earlier records. Nothing
  writes it yet.
- The nightly job runs several operations in one invocation, in parallel. Changes to data run inside the
  maintenance function; the gate rejects other code that writes to the lake or the index.
