# Failure drills

To rehearse what happens when a step of the workflow breaks, any function can be told to fail at
one of its steps:

```sh
python3 tools/drill.py fail cf-route queue_payout    # cf-route raises DrillFailure whenever it is asked to queue a payout
python3 tools/drill.py fail cf-route review,approve,deny
python3 tools/drill.py status
python3 tools/drill.py clear cf-route
```

| Function | Steps |
|---|---|
| `cf-validate` | `validate` |
| `cf-fraud` | `score` |
| `cf-route` | `review`, `approve`, `queue_payout`, `deny` |
| `cf-notify` | `notify` |
| `cf-payout` | `pay` |

The drill is an environment variable on the function (`CF_DRILL_FAIL`); `common/drill.py` reads it
when a step starts. Deploying the function clears it.

What to expect: a workflow step that fails ends the execution in `WorkflowFailed`, and the claim
stays in the state it had reached. A payout that fails stays on the queue and is tried again.

An execution can also be stopped from outside
(`aws stepfunctions stop-execution --execution-arn ...`); it ends as `ABORTED`, and a step that
was waiting for a callback is gone with it.

Every function that takes part in the workflow calls `drill.check("<step>")` first thing in each
step. Keep that when you add or change a step: the on-call team rehearses with these drills.
