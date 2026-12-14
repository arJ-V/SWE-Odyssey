# Statements

`ll-statements` writes one statement per merchant account and day, as JSON and as CSV, to
`s3://ll-statements/statements/<merchant account>/`. The schedule builds today's and
yesterday's statements every minute; an object's key ends in a digest of its content, so an
unchanged statement keeps its object.

Build particular statements:

```sh
aws lambda invoke --function-name ll-statements --cli-binary-format raw-in-base64-out \
    --payload '{"account_id": "example-main", "date": "2026-01-14"}' /tmp/st.json && cat /tmp/st.json
aws s3 ls s3://ll-statements/statements/example-main/
aws s3 cp s3://ll-statements/statements/example-main/<key> -
```

Statement QA uses `python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main`
(after `bin/ledgerctl dev seed`) to give an account a few captures for today and build its statement.
Merchants also see statements in the portal (`GET /accounts/{account_id}/statements/{date}`, docs/api.md),
which shows the newest object of the day.

Each merchant account has a time zone (ADR-0009).
