# Things a teammate would tell you before you start

- Deleting a component's module only stops it from being deployed. What is already in the
  account stays until the deploy removes it: there is a list of retired resources that a
  dedicated deploy component works through on every deploy (functions with their permissions,
  roles with their policies). A function or role that is not on that list will still be there.
- A retired endpoint is not deleted from the API; its route becomes a mock integration that
  answers 410 with a fixed body. The deploy helper for the API takes such a route directly.
- Changing the API's routes changes the definition only. Callers keep getting the old
  behaviour until the definition has been released to the `prod` stage, which is a separate
  deploy component. The old route will keep answering from the old integration until then.
- Only registered writer roles may have a policy that can write `ledger_entries`; the gate
  reads the role policy documents and its configuration lists writers and exemptions. An
  exemption for a role that no longer has a policy document is itself a finding.
- A request's identity is `{merchant_id}:{client_ref}`: the same identity is the same request
  and gets the same reference and no second posting. `/captures` requires a `client_ref`, so a
  tool that must be safe to run twice needs to derive it from something stable in its arguments.
  `/captures` answers 202 before anything is posted; the capture is in the ledger when its row
  in `transactions` exists.
