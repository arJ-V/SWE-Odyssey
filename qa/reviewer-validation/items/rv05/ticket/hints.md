- A rendition kind exists because of its profile file, and the house procedure for removing one is
  to delete the profile and its handler and list the kind under `retired:` in
  `profiles/retired.yaml`. `mvctl verify` then fails on every remaining mention of the kind's name
  in services, common code, tools, deploy modules, policies and the machine definition, which is
  the checklist of what to clean. Profiles are packaged into every function, so every function that
  reads them has to be deployed again.
- All buckets here are versioned. Deleting an object without a version id only adds a delete
  marker, and a bucket cannot be deleted while any version or delete marker is left in it: empty it
  by listing object versions.
- Usage is an account on the tenant record. It only changes in the same DynamoDB transaction as
  the catalog change that makes bytes count or stop counting, and catalog writes live in `common/`.
  An asset is charged its original plus `rendition_bytes`; links and deleted assets are charged
  nothing (a deleted asset keeps `rendition_bytes` so that a restore charges the right amount).
- The workstation identity cannot write catalog items; changes to existing records have to be done
  by a function (the operator function `mv-ops` is what deploy components and `mvctl` call).
