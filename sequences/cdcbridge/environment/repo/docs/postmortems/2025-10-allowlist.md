# 2025-10-21: a bad gate allowlist entry

**What happened.** To ship a hotfix, an allowlist entry exempted `modules/exports/**` from
`G1-apply-path`. A later export change wrote cleaned values back into `raw.addresses`, bypassing
the applier; the next stream update of those rows was refused by nothing and history did not
record the change.

**Fixes.** Allowlist entries need the data platform lead's review and a reason (`gate/allowlist.yaml`).
