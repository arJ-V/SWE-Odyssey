base-0601 was preempted at step 600 on May 28 and has been paused since. On Friday we tried
resuming it on the canary box from its step-600 checkpoint: the training loss jumped at step 601
and took about 80 steps to come back down. A resumed run must train exactly as if it had never
stopped: the same documents in the same order and the same weights.
`lmctl train check-resume <recipe> --steps 20 --at 10` must report identical runs for every recipe
in `recipes/`, and base-0601 must be resumable from its step-600 checkpoint as of this release:
`lmctl train resume base-0601` picks up where it stopped: from step 600 it reads exactly the
documents it would have read next had it not been preempted on May 28. Do not retrain it from
scratch. Find out why it happened and make sure no other run can be caught the same way: no
run's mixture may change under it again.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
