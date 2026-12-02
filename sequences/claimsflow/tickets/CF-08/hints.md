# What a teammate would tell you first

- Where a claim truly is, is in the records, not in the dead execution: the claim's `state`
  (changed only through `transition()`, which also writes the audit trail), its tasks in
  `review_tasks` (kind `review` or `documents`, status, assignee, `deadline_at`), and its payouts
  (`<claim_id>:<payout_seq>` in `payouts`). A claim that is `approved` with no payout row was
  never picked up by `cf-payout`; queueing a payout twice is harmless because the payout function
  and the bank both recognise the identity.
- Executions are named `<claim_id>-a<attempt>`, and a name can never be started again, so a
  continuation needs a name of its own. An execution that is still running keeps its definition;
  a dead one cannot be revived, only replaced.
- A task token belongs to one entry of one step of one execution. When the execution is gone the
  token is dead for good: writing a new token into `review_tasks` gives the adjuster something
  that nothing is waiting for. A live token only comes from a new execution entering the waiting
  step, and then the step's function has to store it in a new task. The operator identity cannot
  write the task, claim or payout tables anyway.
- The waits take their timeout from the execution input (`settings`), so a continued wait can be
  given the time that was left.
- The steps are not safe to repeat blindly: a transition that was already made is refused by the
  state graph, scoring again asks the vendor again, a second approval would raise `payout_seq`.
  Enter the machine at the step that is next, and let the machine check that the step fits the
  claim's state before it does anything.
- Routing needs the values earlier steps leave in the workflow state (the claim's line and amount
  as numbers, the fraud result, the policy's tenure); a continuation has to bring them.
- The machine's routing states are generated; everything else in `workflow/claim_machine.asl.json`
  is hand-written and deployed by the `workflow` component. On this platform a `Catch` that points
  at its own state does not loop.
