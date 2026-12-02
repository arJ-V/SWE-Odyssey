# What you need to know about this system

- A log subscription hands its function base64 of gzip of JSON. The JSON has a message type and a
  list of log events, each with an id, a timestamp and the line. Some deliveries are control messages
  and carry nothing to forward. An audit line starts with `AUDIT ` followed by the event as JSON.
- The stream hands a batch over again, with the same sequence numbers, when the function that read
  it failed. Nothing in this system remembers which batches it has stored.
- Parts of a partition are numbered 1, 2, 3 without gaps, and each part's index item carries the hash
  of the part before it. Index items are meant to be written once, and a number belongs to whoever
  claimed it with a conditional write.
- The content of a stored part may change only through the one shared change function, which also adds
  a record of the change to the index. Deleting an object or an index item breaks the chain, and the
  gate rejects any other code that writes to the lake or the index.
- The operator identity cannot write the lake or the index. Maintenance runs as an operation inside
  the maintenance function, and the tools only call it.
- Shared code is packaged into every function. A function sees a change to it only once it has been
  deployed again.
