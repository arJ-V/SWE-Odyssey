# What a teammate would tell you first

- Tenant role policies are rendered from one template in `iam/templates/` (JSON with `{{ variable }}`
  placeholders; the variables come from the tenant's recorded resources: its queue ARN, parameter
  ARN, secret ARN, key ARN). The role handler writes the rendering to the role when it runs; nothing
  rewrites existing roles when the template changes, so a template fix alone changes no live role.
- The template today allows `sqs:*` on `arn:...:t-*` and reading parameters under
  `/tf/tenants/*`. In IAM, `*` in a resource matches any characters, so `t-*` is every tenant's
  queue. Policy evaluation: an explicit Deny wins over any Allow, and anything not allowed is
  denied. Adding a Deny that lists the other tenants is not a fix: the list is stale as soon as a
  tenant is created. Name the tenant's own resources exactly instead.
- The policy tests in `iam/tests/` only cover the tenant's own resources today. A case names a
  resource by `kind` and `owner` (`self` or `other`) or by a literal ARN, and `tfctl policy-test`
  (also run by the gate) evaluates them with the bundled simulator. The existing own-queue case
  uses the kind `queue`, which means the jobs queue and the dead-letter queue.
- The worker evaluates the tenant's attached policy itself before every call it makes for the
  tenant (receive and delete on the jobs queue, reading the parameter path, reading the secret,
  decrypting with the key). If the new policy misses one of those, the tenant's jobs fail.
- The workstation identity cannot be used to bypass the system for tenant changes in general;
  rewriting roles goes through the role handler by invoking the provisioner (as `tfctl backfill`
  does), and a migration module runs the same thing on deploy.
- Gate rules are modules in `gate/rules/`, found by listing the directory.
