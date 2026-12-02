# Runbook: maintenance operations

The operator identity cannot write lake objects or index and vault items. Whatever changes
stored data runs inside `al-ops`, which is invoked with `{"op": "<name>", ...parameters}`:

```sh
bin/lakectl op ping                      # lists the operations this deployment has
bin/lakectl op stats tenant=t-acme
bin/lakectl op vault-backup
```

`key=value` pairs become the parameters (values are read as JSON when they parse). The answer has
`op`, `status` (`ok` or `error`) and the operation's own fields.

| Operation | Parameters | Does |
|---|---|---|
| `ping` | | Lists the operations |
| `stats` | `tenant`, `dt` (both optional) | Parts and events per partition, from the index |
| `vault-backup` | | Copies the vault's token items to `token_vault_backup` |
| `run-batch` | `steps` (a list of operations with their parameters), `parallel` | Runs the steps in one invocation, in order or, with `parallel: true`, at the same time. The nightly maintenance run is one `run-batch` |

## Adding an operation

An operation is a module in `services/ops/operations/` with `NAME`, `SUMMARY` and
`run(request) -> dict`; the function finds it by listing the directory. An operation that changes
the content of a part does so through `common/partition.py:mutate()`
(`adr/0003-rewrite-records.md`). An operator script in `tools/` that needs a change made invokes
the operation; it does not write data itself.
