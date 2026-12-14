# Reconciliation

`ll-reconciler` compares, for every ledger account, the balance in `balances` with the sum of
the account's entries (credits minus debits). It runs every five minutes.

Run it now, for everything or for one merchant account:

```sh
aws lambda invoke --function-name ll-reconciler --cli-binary-format raw-in-base64-out \
    --payload '{}' /tmp/recon.json && cat /tmp/recon.json
aws lambda invoke --function-name ll-reconciler --cli-binary-format raw-in-base64-out \
    --payload '{"account": "example-main"}' /tmp/recon.json && cat /tmp/recon.json
```

The answer lists the findings of the run. Findings are also kept in `recon_findings`, one row
per ledger account:

```sh
aws dynamodb scan --table-name recon_findings
```

`bin/ledgerctl findings list` shows the open findings.

A finding means the books are wrong for that account. Finance works findings: it finds out why,
decides whether payouts of the merchant must stop meanwhile (a payout hold, ADR-0011), and has
the cause fixed. A finding stays open until someone closes it.
