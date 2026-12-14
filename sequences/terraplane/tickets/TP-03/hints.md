- The prod notify stack still uses the v1 topic and queue modules. The v1 queue builds its names from
  the region it reads with a data source (`<name>-<region>`, the dead-letter queue
  `<name>-dlq-<region>`).
- A module call with `depends_on` makes OpenTofu read every data source inside it during apply, not
  during plan, whenever anything it depends on has a pending change, even an in-place update. A name
  built from such a data source is unknown at plan time, and an unknown name forces a replacement.
- The v1 topic module stamps a `last_applied = timestamp()` tag on every apply, so the topic always has
  a pending change.
- A waiver covers exact addresses and actions in a protected environment; retiring one means removing
  its entry (and the file when it is empty).
- Published module versions never change: a fixed module is a new version, published, and the stack
  moves to it.
- notify's fan-out topic has a second subscriber: email's digest queue, in email's own stack, which reads the topic's ARN from notify's outputs.
