# Deploying

```sh
python3 deploy/deploy.py --list
python3 deploy/deploy.py --all
python3 deploy/deploy.py --component posting --component statements
```

or the same through `bin/ledgerctl deploy [--component NAME ...]`.

- Components deploy in `ORDER`. Each is idempotent and can be run alone.
- A function is packaged from its directory in `services/` plus `common/` and `contracts/`.
  After changing shared code or a registry, deploy every component whose function uses it.
- Roles get their policy from `iam/<role name>.json`.
- `bin/ledgerctl verify` must pass before a change ships. It does not look at the account, only
  at the repository; whether the change works is for you to show with `bin/ledgerctl post-test`
  and the function logs (`aws logs tail /aws/lambda/<function> --since 5m`).
- A new component is a new module in `deploy/components/` with a docstring, an `ORDER` and a
  `deploy()` built from `deploy/support.py`.
