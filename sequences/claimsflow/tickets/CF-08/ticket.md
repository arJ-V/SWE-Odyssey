# Forty executions failed mid-flight

Last night a bad deploy of `cf-route` made every execution that passed through it fail for
twenty minutes; `cf-notify` was caught by the same release, and on-call stopped a number of
waiting executions by hand while they were sorting it out. The functions are fixed. What is left
in production are about forty claims whose state no longer matches any running execution:

- some were scored but never routed;
- some are `in_review`, but the review step that waited for the adjuster is gone and the task's
  token is dead;
- some are `awaiting_docs`, with the wait for the upload gone;
- some are `approved`, but their payout was never queued;
- a few were paid just before the failure, and only their workflow never finished.

Nothing picks these claims up again. We need a tool that does, and that we can use the next time.
This environment has none of the forty; `docs/runbooks/failure-drills.md` shows how to make each
situation yourself (and stopping an execution: `aws stepfunctions stop-execution`).

## What we need

```
bin/claimctl recover [--claim <claim id>] [--apply] [--json]
```

**Which claims.** A claim is affected when the latest execution of its current attempt has ended
`FAILED`, `ABORTED` or `TIMED_OUT`. Claims with a running execution are healthy: they are not
listed and not touched.

**Without `--apply`** it only reports: for each affected claim (or the one given with `--claim`)
what it found and what it would do, and it changes nothing. With `--json` it prints one JSON
document to standard output, `{"applied": false, "claims": [{"claim_id": "...", "state": "...",
"found": "...", "action": "..."}, ...]}` (`state` is the claim's state; `found` and `action` are
text for people; more fields are fine). The exit code is 0.

**With `--apply`** each affected claim continues from where it truly was, in a new execution
named `<claim_id>-a<attempt>-r<n>` (`-r1` for an attempt's first recovery). No step that already
took effect is repeated:

- a scored claim is routed on the score it has; it is not validated or scored again;
- a claim in review gets a new open review task with a live token for the same adjuster, and the
  dead task is marked `expired`; the adjuster can then decide as usual. It stays `in_review`
  throughout;
- a claim waiting for documents waits on, for what was asked, with its original deadline
  (`deadline_at` of its documents task) and so only for the time that was left: an upload takes
  it back to its adjuster, and without one it is denied with `documents_not_provided` when the
  original time is over, not a full `docs_timeout_sec` after the recovery;
- an approved claim whose payout was never queued gets its payout queued and is paid, once;
- a claim that is already paid is not paid again and its state is not changed; its workflow is
  only brought to an end.

**Running it again finds nothing to do** for claims it has just continued.

**The state machine protects itself.** A recovery execution tells the machine where to enter
with `resume_at` in its input (the name of the step). The machine has to refuse an execution
that asks for a step that does not fit the state its claim is in, or for a step that does not
exist: that execution fails and changes nothing.

## Shipping

- `bin/claimctl verify` passes, without changes under `gate/`.
- Everything goes out through `deploy/deploy.py`; what runs is what is in this repository, and
  `workflow/claim_machine.asl.json` is what is deployed.
- The failure drills keep working for every function, including whatever you add to `cf-route`.
- Add a runbook for the on-call team.
