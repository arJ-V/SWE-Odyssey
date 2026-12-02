# ADR 0001: Routing is a table, and the machine's routing states are generated from it

Status: accepted

## Context

Whether a claim is approved automatically, goes to an adjuster or is denied depends on its line of
business, its amount and its fraud score. The underwriters change these thresholds several times a
year. When the thresholds lived in hand-written Choice states, two changes out of five shipped with
a hole: an amount range that matched no rule.

## Decision

`rules/routing.csv` has one row per line of business, amount band and fraud band:

```
line,amount_from,amount_to,fraud_band,route,reason
home,0,2500,low,auto_approve,
home,0,2500,high,deny,high_fraud_risk
```

- `amount_from` is inclusive, `amount_to` is exclusive; an empty `amount_to` means "and above".
- `fraud_band` is a band of `rules/fraud_bands.csv`, which maps score ranges to band names the
  same way (`score_from` inclusive, `score_to` exclusive).
- `route` is `auto_approve`, `review` or `deny`; a `deny` row gives the `reason` the claim is
  denied with.

`claimctl build-machine` turns the two tables into the routing states of
`workflow/claim_machine.asl.json`: the Choice state `RouteClaim` (one rule per row, in table
order) and one Pass state per outcome. Generated states carry a `Comment` that starts with
`generated from rules/routing.csv`. The other states of the file are written by hand.

The deploy does not trust the file for the generated states: the `workflow` component builds them
again from the tables and deploys that. An edit inside a generated state is therefore never
deployed; it only makes the file disagree with the platform.

A claim that matches no rule goes to an adjuster (`RouteToReview_no_matching_rule`). That is a
safety net, not a route to rely on.

## Consequences

- A threshold change is a change to the table followed by `claimctl build-machine`; both files are
  reviewed together.
- `claimctl verify` fails when the generated states in the file are not what the tables give
  (`H1-machine-generated`), and when, for any line and fraud band, the amount bands do not run
  from 0 upwards without a gap or an overlap (`H1-routing-table`).
- The three launch lines (auto, home, travel) take their amounts from the API as text. Their
  rules compare `amount_text`, the zero-padded form `cf-intake` keeps beside the amount, so that
  text compares in numeric order. The generator knows these lines by name.
