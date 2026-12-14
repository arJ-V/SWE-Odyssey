- Read routes are governed by policy, not by a route `scope` (the route audit refuses one), and a
  route bundle applies only to the routes it lists: the bulk routes have a bundle of their own.
- route/bulk v1 has a rule, `files-bulk-read`, that lets any token run file exports without
  `bulk:export`; the contractor's export went through it.
- Production's access records show who else uses that rule: `gatectl traffic --decided-by
  route/bulk@1 --group-by actor` lists the exporters; of those, only t-dune's two BI tokens
  (`bi-nightly-1` and `bi-nightly-2`, `gatectl credentials list --tenant t-dune`) and the contractor
  lack `bulk:export`. The BI tokens were issued on 2025-08-14, before `bulk:export` existed (route/bulk
  v1 was activated on 2025-09-22, `gatectl policy status`), when no token could carry it; their
  tenant's plan grants exports, and they export every night at 02:10: they are entitled to keep
  doing so. A token issued today without `bulk:export` is not. Allow those two tokens by
  name (`token:t-dune/<jti>`) or by an issue-date condition; a rule for every t-dune token, or for
  every token whose plan grants exports, lets tokens issued without the permission through.
- A deployed bundle version never changes. A new version that drops a rule of the one it supersedes
  must list it in `retires`; otherwise the gateway refuses the version and keeps enforcing the old
  one, while deploy, `policy status`, `check-policy` and `verify` all report success. Only
  `/admin/snapshot` (`enforced`) and the gateway's log show it.
- Enterprise credentials carry `support:read`, which the platform layer lets read anything before
  the route layer is asked; a test with an enterprise integration token proves nothing about the
  bulk rules.
