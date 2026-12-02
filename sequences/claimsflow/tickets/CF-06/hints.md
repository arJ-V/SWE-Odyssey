# What a teammate would tell you first

- Step Functions will not start a second execution under a name that has been used: with the
  same input and the first one still running you get the running one back, otherwise the start
  fails, also long after the first execution has finished. Claims' executions are named after
  the claim today, so a reopened claim needs a name of its own per attempt.
- New states and moves go into `model/claim_states.yaml` first, each move with the function that
  makes it; that function's role needs write access to `claims` (`claimctl verify` compares the
  role files with the model), and the state only changes through
  `common/claims.py:transition()`.
- A payout is identified by `<claim_id>:<payout_seq>`; `cf-payout` reserves that identity in
  `payouts` before it calls the bank. A second payout of a claim needs the next sequence number,
  or it is taken for a repeat of the first.
- Limits are enforced where the money moves: in `cf-payout`, in the same DynamoDB transaction
  that writes the payout row and raises the policy's paid total. Working out "what is left" from
  a read made earlier (at approval, or outside the transaction's condition) lets two claims
  approved together both see the full remainder. A cancelled transaction tells you which of its
  conditions failed.
- The workflow input is JSON; values read from DynamoDB are decimals and have to be turned into
  numbers before they go in, or the routing rules will not match them.
- API routes are added in the `claims_api` component; request models are in `model/api.yaml`.
