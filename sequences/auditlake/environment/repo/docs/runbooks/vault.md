# Runbook: the token vault

`token_vault` holds two kinds of item:

| pk | Content |
|---|---|
| `<tenant>#datakey` | `kind: datakey`, `wrapped`: the tenant's data key, wrapped by KMS `alias/al-vault` |
| `<tenant>#tok_...` | `kind: token`, `ct`: the sealed value, `field`, `vhash`, `created_at` |

Data keys are created on first use (`common/crypto.py:data_key`). Unwrapping one needs the
encryption context it was created with.

## Backup

`token_vault_backup` is a copy of the token items, refreshed by

```sh
bin/lakectl op vault-backup
```

which runs nightly in production; the seeder takes one when it has loaded the sample data. The copy exists so that a mistaken
delete in the vault can be undone; it holds no data keys. It is as sensitive as the vault itself.

## Looking up a token

There is no tool that prints a value: ask the query API with `reveal=true` and the tenant's admin
key (`runbooks/query.md`).
