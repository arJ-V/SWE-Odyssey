# IAM

- `tf-*-role.json`: the inline policy (`access`) of each platform role, applied by the role's deploy
  component.
- `templates/worker.json.j2`: the policy of every tenant role, rendered per tenant (ADR 0004).
- `tests/*.yaml`: policy tests. Run them with `bin/tfctl policy-test`.

The account this is developed against does not enforce IAM, which is exactly why the policies are
tested here and why the worker checks tenant policies itself: nothing else would notice a mistake.
