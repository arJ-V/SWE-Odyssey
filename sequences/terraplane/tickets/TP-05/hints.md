- Environments are declared in the catalog, in the order deploys apply them, each marked protected or
  not; each service lists the environments it runs in. Every stack passes its environment and service
  to the context module, which refuses anything the catalog does not list and builds the tags.
- A protected environment refuses plans that delete or replace anything without a waiver; an
  unprotected one applies whatever its plan says, and it is applied before the environments after it.
- Each environment has its own data key, held by its platform stack; bucket modules find it by the
  environment's alias, and every role that uses a bucket is granted that bucket's key.
- Values that differ between environments reach the code as settings in each stack's definition.
- Prod's search queue and bucket are declared with literal names that contain no environment. Those
  names are prod's own objects: any stack that declares the same names manages prod's objects.
- Creating a queue that already exists with the same attributes quietly returns the existing queue,
  which the new stack then manages; creating a bucket that already exists is refused.
- In production, on-call tuned prod's outbound notify queue in the console: 14 days' retention, 10 receives
  before the dead-letter queue, a 15-second delivery delay. The v1 queue module leaves those values alone,
  so plans are empty while the code says 4 days and 5 receives. A copy keeps what runs and states it in
  the stack's settings.
- In production, `alias/tp-staging-data` already exists: a 2026-10 spike pointed it at prod's data key.
- `bin/planectl env diff <env> <env>` compares two environments' stack code and settings.
