# Deploying a policy change

Policy is ADR 0003; read it before changing a bundle.

- A deployed bundle version never changes. A change, a rollback included, is a new version of the
  bundle (ADR 0003, "Versions"); `policies/bundles.lock` records every version's sha256, and
  `bin/gatectl policy lock` adds the entries of new files.
- A change is done when the running gateway behaves as intended, not when the files are clean.
  What a change is about goes into `policies/matrix.toml` as cases; `bin/gatectl matrix-test
  --matrix policies/matrix.toml` runs them against the running gateway.
- `bin/gatectl deploy --component policies` activates the newest version of each bundle that has
  files in the repository; `bin/gatectl policy status` lists the versions the database holds.
- Production may hold versions pushed from the console (ADR 0011). `bin/gatectl policy pull
  <layer>/<name>` brings them into the repository before a release changes that bundle.
