# What a teammate would tell you first

- Routing is a table. `rules/routing.csv` has one row per line, amount band and fraud band
  (`amount_from` inclusive, `amount_to` exclusive). The Choice states of the claim machine are
  generated from it with `claimctl build-machine`; the deploy rebuilds them from the table, so a
  hand edit in the generated states is never deployed. `claimctl verify` fails when the file's
  generated states are stale and when a line's amount bands have a gap or overlap in any fraud
  band.
- A Choice rule that compares numbers does not match a value that is a string: the claim silently
  takes the default branch (here: review). The API currently passes `amount` on as text, and the
  three existing lines only work because the generator special-cases them to compare a
  zero-padded text copy. A new line gets numeric rules, so its claims all fall to the default
  until amounts reach the workflow as numbers.
- A line of business is described in three places that the gate checks against each other:
  `model/lines.yaml` (required fields, allowed values, validation checks, the limits its policies
  hold), `rules/routing.csv`, and the seed's policy plan. The seed adds policies for a line that
  has none when it is deployed again.
- Limits live on the policy and are enforced by the payout function, where the money moves, not
  at approval.
- A claim's state changes only through `common/claims.py:transition()`; validation failures are
  raised by the validation step and become a denial with the reason.
- YAML in `model/` and `rules/` is read inside the functions by a small loader that only
  understands a subset; the gate compares it with a real YAML parser.
