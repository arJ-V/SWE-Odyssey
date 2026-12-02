# Things a teammate would tell you before you start

- Every merchant account has an IANA time zone in SSM at `/ledgerline/accounts/<account id>/tz`
  (UTC when the parameter is missing), and there is a shared helper that reads it. `zoneinfo` works inside the functions.
- Entries carry `posted_at` in UTC, and it is the time the request was accepted, not the time
  the poster ran.
- Registries live in `contracts/` as YAML that must stay inside the subset the repository's own
  reader understands (the gate compares it with a full parser), and they are packaged into
  every function. Amounts on a statement are formatted by the money module with the account's
  currency.
- Every gate rule is one module in the gate's rules directory, found by listing the directory. A
  finding names the rule and the file or entry, nothing else.
- The statements role may put and get objects but not delete them.
