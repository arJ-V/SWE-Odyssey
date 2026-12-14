During Tuesday's release, the one that added `orders.priority`, partners' GET requests that touch
orders hung while writes went through.

Releases must not freeze reads: every GET is still answered, and none may wait more than 2 seconds
because a release is running, whatever else is reading at the time. Our documented rules still hold.

`shiftctl verify` must pass.
