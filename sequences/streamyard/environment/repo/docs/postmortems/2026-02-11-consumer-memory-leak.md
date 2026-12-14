# Postmortem: sy-payments out of memory (2026-02-11)

**Impact.** sy-payments restarted 14 times in an hour; payments landed up to 6 minutes late.

**What happened.** The runner kept every fetched record of a partition queued while that
partition's worker retried a failing write. One partition's backlog grew without bound while the
others went on fetching.

**What we changed.** Workers pause fetching their partition when its queue passes 5,000 records and
resume at half (`pkg/consume`, QueueHigh). A test in `consumetest` holds a handler and checks the
queue stops growing.
