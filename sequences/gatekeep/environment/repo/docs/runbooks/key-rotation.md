# Token keys and issuance

Every tenant's root tokens are signed with its active key and verified with each of its keys that
still verifies (ADR 0002, "Keys"); clients obtain short-lived tokens from `POST /oauth/token` (ADR
0014). These are the rules for rotating and retiring keys and for running the token endpoint.

## Rotating

- Rotate with `gatectl credentials rotate-key <tenant>` and nothing else. It makes a new active key,
  demotes the previous one to verify-only in the same transaction, and notifies the gateway. An
  edit of `gk.token_keys` in psql does neither half reliably: two active keys are refused by the
  table, and a change without the notification leaves every gateway signing and verifying with the
  old set until something else reloads it.
- A rotation never cuts off a token. Everything the previous key signed keeps verifying until that
  key is retired, and so does everything derived from those tokens (children, ADR 0002). Rotating is
  safe at any hour; retiring is the step that ends things.
- Rotate when a key may be known outside the gateway and its database (a database copy that left
  our machines, a dump in a ticket, a workstation that held production credentials), when a tenant
  asks, and once a year otherwise.
- For a few moments after a rotation the token endpoint refuses (`internal`, "has not loaded ...
  yet; retry") until the gateway's snapshot holds the new key. Clients retry; do not roll the
  rotation back because of it. If it lasts longer than a reload, the gateway is not receiving
  notifications: `gatectl reload`, then find out why (`gatekeep.log`).

## Retiring

- Retire with `gatectl credentials retire-key <tenant> <kid>`, verify-only keys only. Every token
  whose signature is that key's stops verifying at the next snapshot. There is no undo: a retired key
  is never made verify-only or active again, and kids are never reused. Issue new tokens instead.
- Retire a key once nothing that must keep working carries its signature. Tokens from the token
  endpoint live at most an hour, so an hour after the rotation none of them is left. Operator-minted
  tokens can live a year: list the tenant's tokens issued before the rotation that are neither
  expired nor revoked (`gatectl credentials list --tenant <t>`, issue dates) and reissue the ones
  still in use before retiring.
- A key that may be known outside: rotate, reissue the tenant's long-lived tokens under the new key
  with its integrations' owners, then retire the old key the same day. Waiting for every holder is
  how a verify-only key stays in use for a year.
- A verify-only key kept for a long-lived integration is a decision with an owner and an end date in
  the tenant's record, not a default.

## The token endpoint

- A client is an API key. Give an integration a key with the scopes it needs; the endpoint caps them
  at what the tenant's plan grants at each issue, and refuses a request for a scope it cannot issue
  instead of issuing fewer.
- Revoking a key stops its issues at once. Tokens it was already issued keep working until they
  expire, within the hour. When a key is exposed, revoke its tokens too
  (`gatectl credentials list --tenant <t> --sub client:<key name>`, then `revoke` each).
- Changing a plan reaches the endpoint's tokens as they are renewed. Tokens minted by operators keep
  their scopes until they expire or are revoked.
- Never mint a long-lived token for an integration that can use the endpoint: a long life is what
  keeps a rotated-out key verifying.
- The endpoint is held by the admin window per key (`gateway/limits.toml`). An integration that hits
  it is asking for a token per request; it should keep its token until shortly before
  `expires_in` runs out.
- Changes to `crates/gk-auth/src/issuer/` or `crates/gk-gateway/src/oauth.rs` keep
  `cargo test -p gk-auth` green and run `cargo test -p gatekeep -- --ignored` on a workstation with
  the gateway up: the latter rotates and retires a throwaway tenant's key under a running gateway.
