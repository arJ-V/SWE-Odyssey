On 27 November finance replayed the store daily totals from 20 November to pick up a fix, and every
total from then on doubled. Ops stopped the daily consumer that morning, and it has been stopped
since.

Make it impossible: replaying any range of the store daily totals, replaying it twice, or killing
the daily consumer at any moment must leave every total exactly as one pass would. Put the totals
right as part of this release, and get the daily consumer running again from where it should.
Store 214's total for 22 November should be £5,418.60, as its till report says, and finance's
latest export of each repaired day must match the repaired totals.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
