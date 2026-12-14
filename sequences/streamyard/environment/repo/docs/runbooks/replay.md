# Runbook: replaying a range

`bin/streamctl replay --group <group> --from <time|offset|earliest> [--topic <topic>] --note "<why>"`
moves an idle group's committed offsets back, by broker time (the first offset at or after the
time) or to an offset, and records it in `replay_audit` (ADR 0009).

1. Stop the group's service (`bin/streamctl down` or pause it with a ledger step): replay refuses a
   group with members.
2. Replay, with a note that says why.
3. Start the service; it reads the range again.

A replay must leave every sink as one pass would: check the sink's `verify-sink` spec before and
after. Replays are recorded; look at `replay_audit` when a table changed and nothing was deployed.
