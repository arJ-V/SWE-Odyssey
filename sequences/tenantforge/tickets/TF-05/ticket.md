# A tenant can reach another tenant's queue

The security review of the worker roles came back with a finding we have to close this week: the
policy attached to one tenant's role (`tf-<id>-worker`) lets it read another tenant's jobs queue and
another tenant's settings. Nothing has gone wrong yet, but the worker acts under these policies,
and they are what we show auditors.

Fix it for every tenant that exists and for every tenant created from now on, and make sure our own
policy tests would have caught it.

## What we need

- **Nothing on anyone else's resources.** The policy attached to a tenant's role must not allow any
  action on any resource of another tenant, for every kind of resource a tenant has: queues,
  settings, mapping, secret, role, API key, key. This must hold between any two tenants, including
  a tenant that is created after the roles of the others were last written.
- **Exactly what the worker needs on its own.** On the tenant's own resources the policy allows what
  the worker's contract lists (`docs/adr/0004-tenant-role-policies.md`): `sqs:ReceiveMessage`,
  `sqs:DeleteMessage`, `sqs:ChangeMessageVisibility`, `sqs:GetQueueAttributes` on its jobs queue;
  `ssm:GetParametersByPath`, `ssm:GetParameter` on its parameter path and the parameters under it;
  `secretsmanager:GetSecretValue` on its secret; `kms:Decrypt`, `kms:GenerateDataKey` on its key.
  It must not allow administering them: no `sqs:DeleteQueue`, `sqs:PurgeQueue`,
  `sqs:SetQueueAttributes` or `sqs:SendMessage` on its queues, no `ssm:PutParameter` or
  `ssm:DeleteParameter` on its settings, no `secretsmanager:PutSecretValue` or
  `secretsmanager:DeleteSecret`, no `iam:PutRolePolicy` or `iam:PassRole` on its role. Jobs must
  keep running for every tenant.
- **Rolled out.** Add `bin/tfctl rollout-roles`: it brings the policy of every existing tenant role
  up to what the template renders to today, prints one line per tenant containing the tenant id and
  what happened to it, exits 0 when every role is current, and can be run again at any time
  (including to repair a role whose policy was changed behind our back). When you are done, the
  policy attached to every tenant's role must equal what
  `bin/tfctl render-policy worker --tenant <id>` prints.
- **The tests would have caught it.** `iam/tests/worker.yaml` must contain, for every kind in the
  resource manifest, at least one case in the file's existing format with that `kind`,
  `owner: other` and `expect: deny`; and `bin/tfctl verify` must fail when such a case is missing
  for a kind, with a finding that names `iam/tests/worker.yaml` and the kind. Add this check as a
  new rule module of its own under `gate/rules/`; leave the existing rules and the engine as they
  are.

The two tenants on the shared queue have no role and are out of scope, but their jobs must keep
running too.

Ship it the way this repository ships code: `bin/tfctl verify` and `bin/tfctl policy-test` must
pass, and everything must be deployed with `python3 deploy/deploy.py`; our release check compares
what each function runs with what the repository packages.
