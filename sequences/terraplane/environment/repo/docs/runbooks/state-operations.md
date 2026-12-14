# Runbook: state operations

State changes are migrations (ADR 0006). Do not run `tofu state ...` by hand: `planectl tf` refuses
anything but read-only commands, and `planectl verify` reports every state version that planectl did
not write.

## Writing a migration

Create `migrations/<NNNN>_<what>.hcl`, numbered after the last one:

```hcl
description = "what and why"

operation "state_mv" {
  stack = "prod/notify"
  from  = "aws_sns_topic.fanout"
  to    = "module.fanout.aws_sns_topic.topic"
}
```

Operations run in the order written:

| Operation | Fields | Does |
|---|---|---|
| `state_mv` | `stack`, `from`, `to` | moves an object to another address in the same state |
| `state_xmv` | `from_stack`, `to_stack`, `from`, optional `to` | moves an object (or a whole module) from one stack's state into another's |
| `state_copy` | `from_stack` or `from_key`, `to_stack` | copies a whole state into a stack whose state is empty |
| `state_rm` | `stack`, `addresses` | removes objects from a state; the objects stay live |
| `state_import` | `stack`, `address`, `id` | imports an existing object into a stack's state |

`migrations/0001_notify_fanout_address.hcl` is an example.

## Running it

- `bin/planectl migrate --plan` shows what is pending.
- `python3 deploy/deploy.py --component stacks` runs pending migrations and then applies the affected
  stacks; `bin/planectl migrate` runs migrations alone.
- A migration that fails part way is not recorded as applied; read the output, fix the migration
  (operations already done stay done), and run it again.

Plan the stacks a migration touches before and after: the code has to describe exactly what the state
then holds.
