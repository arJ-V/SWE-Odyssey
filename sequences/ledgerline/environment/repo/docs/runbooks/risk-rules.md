# Risk rules and alerts

`ll-risk-feed` counts every captured payment per card and hour in `risk_signals` (ADR-0016).
`ll-risk-rules` reads those windows, applies the rules of `contracts/risk_rules.yaml`, and keeps
what holds as alerts in `risk_alerts` for risk to decide on (`services/risk_rules/`).

```sh
bin/ledgerctl risk-rules check                       # the contract against the event catalog and the feed's code
bin/ledgerctl risk-rules run --through 2027-04-13T15 --hours 24 --dry-run
bin/ledgerctl risk-alerts list --status open
bin/ledgerctl risk-alerts escalate <alert id> --merchant mer-example --case RV-... --as risk --reason "..."
```

## The contract

- `signals` states what the feed writes: the key prefix, the event it counts and the event field it
  keys windows on (`identity`). The contract is checked, not trusted: the field must be in the
  event's current schema, and the feed's own `signal_key()` (packaged with `ll-risk-rules`) must key a
  detail carrying it as `<prefix><value>`. **While either fails, no rule runs** (answer
  `signals_contract_broken`): windows keyed on something else would be counted as other cards.
- A change to what identifies the payer on `EntryPosted` is therefore a change to this contract in
  the same release, and `risk_rules` is deployed with it. Windows keep their old keys until they
  expire (14 days): for that time one card can appear under two keys, and velocity across the
  change is undercounted. Rules are not rewritten for it.
- `amount_at_least` is a decimal amount in `amount_currency`, compared with the feed's `amount`,
  which the feed adds up as minor units whatever the payment's currency.

## Alerts

- An alert's id is the rule, a digest of the card's key and the hour. Evaluating hours again,
  on schedule or by hand, raises nothing twice.
- An open alert of a rule for a card suppresses the same rule for that card for `suppress_hours`
  (windows' hours, not the clock's). Decided alerts do not suppress.
- Views never print a card; they show the last four characters of the identity. An alert keeps the
  key only until its newest window expires; then it goes with it.
- Decisions are risk's (`alert_teams`), each with a reason kept in the history: `ack`, `dismiss`,
  `reopen` (a dismissed one), `escalate`.
- **Escalating stops payouts through the console, not here.** The payout hold is placed first
  (`POST /holds`, audited, `placed_by: risk`, with risk's case id), then recorded on the alert. The
  hold is lifted as any hold is (ADR-0011); the alert stays escalated.

## Schedules

`ll-risk-rules-hourly` (minute 5) evaluates the last two whole hours; `ll-risk-rules-daily` (03:10
UTC) scores yesterday (risk-scores.md).
