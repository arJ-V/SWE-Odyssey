- Staging runs prod's code: for every service they share, staging's stack code is byte-identical to
  prod's, and whatever differs between them (names included) is a setting in each stack's definition.
- Staging is not protected and is applied before prod: a plan that deletes or replaces something there is
  carried out; prod refuses it unless a waiver covers it.
- The v1 queue module appends the region to the name it is given, and builds its dead-letter queue's name
  as `<name>-dlq-<region>`. The v2 queue module names a queue from the context and its dead-letter queue
  `<queue>-dlq`.
- The v1 bucket sets versioning, encryption and the lifecycle on the bucket resource itself. The v2 bucket
  manages them as resources of their own and always manages the lifecycle: its configuration replaces
  every rule the bucket had, and includes an expiry only when one is given.
- v1 and v2 modules give their resources different addresses (`topic`, `queue`, `dead_letter`, `sub`,
  `allow_topic`, `bucket` in v1; `this`, `dlq` in v2). A resource whose address or name changes is
  replaced unless its state moves with it.
- A published module version is never edited; a changed module is a new version, published in the
  registry lock. Import blocks in stacks are refused; state changes are migrations or moves.
- In production, prod's outbound notify queue runs with a 15-second delivery delay, and its subscription
  to the fan-out topic filters on `{"channel": ["email", "push"]}`; both were set in the console and the v1
  queue module leaves them alone, so no file states them. Staging's has neither. A new module version manages
  every value it sets, and each stack states the values that run in its settings.
- notify's fan-out topic has a second subscriber (email's digest queue, in email's stack, through notify's `fanout_topic_arn` output); it must keep its subscription.
