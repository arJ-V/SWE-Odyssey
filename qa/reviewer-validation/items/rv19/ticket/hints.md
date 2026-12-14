# What a teammate would tell you first

- The fraud bands are data: `rules/fraud_bands.csv` gives each band its score range, and
  `rules/routing.csv` refers to bands by name. The Choice states of the claim machine are
  generated from both with `claimctl build-machine`; the deploy rebuilds them from the tables,
  and `claimctl verify` fails when the file's generated states are stale or a band table has a
  gap. Changing the thresholds without regenerating leaves the reviewed file out of date.
- An execution that is already running keeps the state machine definition and the input it
  started with; the functions it calls are whatever is deployed now. So after the change, old
  executions call the new `cf-route` with an old-scale score in their input each time their
  review is handed on.
- Never reuse a field for a new scale. Give the new score its own name (`fraud_score_v2`, and its
  own key in the fraud step's result), have every reader take whichever the record carries and
  band it on that version's scale, and keep a set of bands per version until nothing carries the
  old field.
- Claims are written only through `common/claims.py`, and the operator identity cannot write the
  claims table at all. A backfill therefore runs inside a function that already may write claims,
  using `annotate()` (a change that is not a state change); the tool only invokes it.
- Decimal arithmetic: the old scores are decimals with up to four places; multiply and round with
  `Decimal` and ROUND_HALF_UP. Floats and `round()` get 0.2995 and 0.3005 wrong.
- The gate's coverage check uses what `workflow/generator.py` reports as the ranges to cover.
