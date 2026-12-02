# Things a teammate would tell you before you start

- What a transaction type does to the books is not written in the poster. It is a rule in the
  posting-rule registry, and the poster refuses a type that has no rule there. A refund needs
  its own rule before any code can post one, and
  the verify gate fails code that names a type without a rule. The reconciler keeps its own
  list of entry types it adds up; a type missing there shows up as a finding.
- Amounts are integer minor units everywhere. The fee on an amount comes from the shared fee
  helper; do not compute it by hand, the gate rejects float arithmetic and literal 100s on
  amounts.
- Nothing can be published to the bus unless its detail-type is in the event catalog with a
  schema file for the version and the file's SHA-256 recorded in the catalog. The shared
  publisher validates against that schema and refuses anything else; the gate rejects code that
  calls EventBridge directly.
- A change to the API's routes is not live when the API component has been deployed. The
  definition and the release to the `prod` stage are separate deploy components; until the
  release component has run, a new route answers 403 "Missing Authentication Token".
- Functions are packaged with the shared `common/` and `contracts/` directories, so a change to
  a registry or to shared code reaches a function only when that function's component is
  deployed again.
