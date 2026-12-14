Dispatch says the zone demand board shows more orders than they are actually handling, in some zones by
a wide margin: in z_castle_02, for example, they have handled 3 orders since midnight UTC, and the
board says 10. They plan tonight's rush from it, so it has to be right before then, for the whole of
today and not only for orders that arrive from now on. The nightly runs read the same order events
(spend, for one), so whatever is behind this must not skew them either, from tonight's run on. Fix it
and ship it with `bin/featctl deploy`. Our documented rules still hold, and `bin/featctl validate`
must pass.
