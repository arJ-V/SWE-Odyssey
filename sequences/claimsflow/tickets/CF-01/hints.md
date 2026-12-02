# What a teammate would tell you first

- A review is a Step Functions callback task. The step only gets a task token if its parameters
  ask for one (`$$.Task.Token`); without that, the function that opens the review task has nothing
  to store. The token is kept in the `review_tasks` row and must not go anywhere else: the gate
  checks which files handle tokens and that they are never passed to events, logs or answers.
- Whatever is returned to a waiting step with `SendTaskSuccess` has to be a JSON document passed as
  a string. A Python dict is refused by the client library before anything is sent, and the
  completion function here swallows that error and reports success.
- A token dies with its step. Once the review step has timed out, any call with its token fails,
  so a reassignment needs the step to be entered again to get a new token.
- In a `Catch` list the first matching entry wins. A catch-all (`States.ALL`) listed before the
  timeout entry takes the timeout too. Lambda errors are matched by the exception's class name.
- On this platform a `Catch` entry that points back at its own state does not loop; go through a
  separate state and come back.
- A claim's state only changes through `common/claims.py:transition()`, which follows
  `model/claim_states.yaml`. A reassignment keeps the claim `in_review`, so it is not a transition.
- The state machine's routing states are generated; the review states are in the hand-written
  part of `workflow/claim_machine.asl.json`. Deploy `review` and `workflow` (or everything).
