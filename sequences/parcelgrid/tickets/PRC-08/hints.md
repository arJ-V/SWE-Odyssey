# What a teammate would tell you first

- **Expiry shows up in the table stream as a REMOVE record.** In AWS a TTL deletion carries the
  DynamoDB service principal in `userIdentity`; here pg-janitor does the deleting and marks the
  item first (`expired_by`), so the old image shows it. A REMOVE record has an old image and no
  new image. pg-projector's status feed assumes there is always a new image, and the projector
  gives up on the rest of a batch when a record makes it fail.
- **A mapping created at LATEST sees nothing written before it existed**, and on this platform
  not even what is written in the first moments after it was created. The projector's deploy
  component deletes the table-stream mapping and creates a new one at LATEST on every deploy,
  so whatever is written in between is never projected. Recreating it at TRIM_HORIZON instead
  replays the whole stream, including every status change that was already announced.
  `ensure_mapping` keeps an existing mapping and its position.
- **Projections are rebuildable, and a bulk load ends with a rebuild**: the projector ignores
  items with `origin: bulk`. The rebuild runs in pg-rebuilder and writes through the entity
  class.
- **Reads page, and a read is old the moment it returns.** The rebuild scans every state and
  then writes board entries from what it read; a parcel that moved on in between gets the entry
  of its old state. A write conditional on the state's `last_event_key` still being the one that
  was read cannot do that.
- `model/` and `projections/` are packaged into every function: deploy every component.
