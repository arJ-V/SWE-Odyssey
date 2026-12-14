# Runbook: waivers

A waiver lets one planned delete or replacement through the no-destroy gate of a protected
environment (ADR 0003). It is the exception: a change whose plan destroys nothing is always preferred.

## Format

`waivers/<env>/<service>.yaml`:

```yaml
waivers:
  - id: W-0123                       # next free id; ids are never reused
    addresses:                       # exact resource addresses from the plan
      - module.x.aws_sqs_queue.this
    actions: [delete, create]        # the plan's action list for those addresses, in order
    reason: why the destroy is acceptable, and the ticket that removes the need
    approved_by: the owning team (change review)
```

A waiver matches a planned change only when both the address and the full action list match.
`planectl verify` prints every standing waiver on every run.

## Rules

- A waiver is added in a change review that shows the plan output, the reason and the ticket that will
  retire it, and the owning team approves it there.
- A waiver lives only as long as its cause: the change that removes the cause retires it.
