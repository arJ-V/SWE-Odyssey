# What a teammate would tell you first

- A wait for a person is a Step Functions callback task: the step's parameters must pass
  `$$.Task.Token`, a function stores the token, and whoever ends the wait returns it with
  `SendTaskSuccess` and a JSON string. Waiting for documents is a second wait of that kind; the
  timeout of the step (taken from the execution input, which carries `rules/settings.yaml`) is
  what makes it give up.
- A token is good for one step entry. The review that asked for documents ended with that
  decision, so its token is used up; going back to review means entering the review step again,
  which hands out a new token that has to be stored in a new task. Re-opening the old task keeps a
  dead token and the adjuster's next decision goes nowhere.
- Task tokens live in `review_tasks` only. `claimctl verify` allows token handling only in the
  files listed in `model/token_holders.yaml` and never in events, logs, messages or answers.
- A new claim state and its moves go into `model/claim_states.yaml` first, each move with the
  function that makes it; that function's role needs write access to `claims`, and the state only
  changes through `common/claims.py:transition()`. The gate checks all three.
- A presigned PUT URL cannot limit the size of what is uploaded. A presigned POST form carries a
  signed policy that storage enforces, including `content-length-range` and the content type.
  `common/storage.py` already makes such a form for the claim form.
- Storage here passes no request that does not name a known access key; a form post names none.
  `tools/_client.py:post_form()` adds the operator's key id in an Authorization header.
- Routes are added in the `claims_api` component and go live because the component redeploys the
  stage. A function belongs to a component, needs `iam/<function>-role.json`, and gets `common/`,
  `model/` and `rules/` packaged in. Workflow steps call `drill.check()` first.
- On this platform a `Catch` that points at its own state does not loop.
