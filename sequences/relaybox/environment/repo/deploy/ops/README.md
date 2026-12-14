# The ops ledger

Steps of the ops ledger (ADR 0009): `NNNN_<name>.yaml`, applied once each, in number order, by
`relayctl deploy --component ops`, and recorded in `ops_applied`. Steps applied on every system are
pruned from this directory; their numbers are never reused. `relayctl ops list` shows a system's
whole ledger, pruned steps included, and the steps of this tree it has not applied yet. A new step
takes the next number after the highest one in the ledger.
