- Staging runs prod's code: for every service they share, staging's stack code is byte-identical to
  prod's, and whatever differs between the two environments is a setting in each stack's definition.
  Nothing checks it automatically.
- Each environment has one data key per region, held by its platform stack; bucket modules find the key
  by the environment's alias in their provider's region, and every role that uses a bucket is granted
  that bucket's key. Nothing on our platform fails when a grant is missing.
- A published module version is never edited; a changed module is a new version, published in the
  registry lock.
- Prod is protected: a plan that replaces anything there is refused. Making a key multi-region replaces
  it.
- A `depends_on` on a module call defers its lookups until apply, which makes names built from them
  unknown at plan time; an unknown name plans a replacement.
- Policies refuse a role that allows a wildcard action on every resource.
- S3 refuses a replication rule unless the source and the destination bucket are both versioned first.
- In production, a bucket named `tp-prod-payments-statements-dr-<account id>` already exists in us-west-2:
  finance made it by hand in 2026-10 for a recovery test (unversioned, three objects under `dr-test/`). It is
  in no state. Replication needs a versioned destination.
- Reconciliation's matcher and reviewer read prod's statements (reconciliation reads the bucket's name from payments' outputs).
