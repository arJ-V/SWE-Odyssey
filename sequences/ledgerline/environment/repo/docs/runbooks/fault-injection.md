# Fault injection

For game days and for rehearsing failure handling there are named checkpoints in the code
(`common/faults.py`). A checkpoint does nothing until a fault is described for it in SSM:

```sh
# make the next two ledger writes that touch kestrel-main.pending fail
aws ssm put-parameter --overwrite --type String --name /ledgerline/faults/ledger_write \
    --value '{"account_id": "kestrel-main.pending", "remaining": 2}'

# slow every ledger write that touches the account by 400 ms
aws ssm put-parameter --overwrite --type String --name /ledgerline/faults/ledger_write \
    --value '{"account_id": "kestrel-main.pending", "delay_ms": 400}'

aws ssm delete-parameter --name /ledgerline/faults/ledger_write     # back to normal
```

| Checkpoint | Where | When |
|---|---|---|
| `ledger_write` | `common/ledger_write.py`, `post()` | after the sequence numbers are read, before the transaction is sent |

`remaining` counts down with every injected failure and the fault stops at zero. A fault names
one ledger account and applies only to writes that touch it, so it is safe to use on a test
account next to live traffic. A running function picks up a new or deleted fault within a second.
Delete the parameter when you are done.
