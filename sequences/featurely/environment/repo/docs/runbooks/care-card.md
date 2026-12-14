# Runbook: customer care's account card

`bin/featctl run care_card --date YYYY-MM-DD` (job `care-card`, 01:20Z) writes
`$FEATURELY_HOME/reports/care_card/<YYYYMMDD>.jsonl`: one card per account, under the owner's id,
sorted. The support console shows an owner's card when the owner calls; the morning call list is the
cards whose action is `call`.

```
bin/featctl run care_card --date 2026-03-02                     # the night's file
bin/featctl run care_card --date 2026-03-02 --account c_000123  # one card, printed
bin/featctl run care_card --date 2026-03-02 --calls             # who to call, most talking points first
```

## What is on a card

`consumers/care_card/card.yaml` names the card's input spec (`models/specs/`), its talking points
(`models/rules/care_flags.yaml`, customer care's rule pack) and its fields. The values are the
account's: refunds and sessions of every profile on the plan added up, the owner's average basket
in dollars, days since the owner's last order (at most 180) and whether the owner opened a support
ticket in 90 days. `profiles_on_plan` counts the owner and the member profiles on the plan that have
features, by the accounts as known when the card runs (ADR 0012: a member keeps its id when it moves
to another plan, so the id does not say whose plan it is on).

A card never names a member profile: the console looks members up on their own.

## When it fails

| Message | Meaning |
|---|---|
| `no <file> for <day>; the job that writes it runs first` | the card's input for the day is not there: run the job that writes it, then the card |
| `spec X reads R, not declared for care_card` | the card's spec reads a ref `registry/consumers.yaml` does not declare for `care_card` |
| `no card for <id>` | not an owner with features; a member's card is its owner's |

## Talking points

Customer care owns `models/rules/care_flags.yaml`. Change it as any rule pack
(docs/runbooks/scoring.md, "Changing a rule pack"), and compare a night's cards before and after
with `bin/featctl score diff` (the cards are JSON lines with a `customer_id`; `diff` compares them whole).
