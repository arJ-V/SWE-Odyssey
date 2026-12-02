# Role policies

One file per role: `iam/<role name>.json` is the role's inline policy, applied by the deploy
component that creates the role (`support.role_policy`). The policy in the account is always the
file in this directory; a role's permissions change by changing its file and deploying the
component.

Policies name the resources they need. No wildcard resources on DynamoDB, SQS or S3, and no
`dynamodb:*`.

`ledger_entries` is special: see `docs/adr/0005-append-only-ledger.md` for who may write it and
how `ledgerctl verify` checks these files.
