Child tokens let a partner hand a narrower credential to a subcontractor. Today
`POST /v1/tokens/child` mints whatever it is asked for, and we found four children with scopes their
parent never had.

From now on a child is an attenuation of its parent and can only ever narrow it: its scopes, its
expiry and its path prefix. A child is its parent with the parent's last signature (the `.<sig>` at
its end) replaced by `~<caveat>.<sig>`, so a root token's child is `gk1.<claims>~<caveat>.<sig>`.
`caveat` is base64url (no padding) of a JSON object with any of `scopes` (a list), `exp` (Unix
seconds), `prefix` (a path) and `label`, and `sig` is base64url (no padding) of HMAC-SHA256 over the
caveat's base64url text, keyed by the raw bytes of the signature it replaced. A token carries only
the last signature of its chain, so nobody can turn a child back into its parent. Anyone holding a
token may attenuate it further, offline, and the gateway accepts chains of any length; the partner
SDKs (`sdk/python/gktoken`, `sdk/ts/gktoken`) build such children offline with `attenuate(token,
caveat)`. A prefix names a subtree of paths, by whole segments.

The endpoint keeps its request body and answers `{"token": "..."}`. Any token, a child included, may
call it: a prefix limits what a token reaches through the gateway, not the gateway's own routes. A
request that would widen anything is refused with 400 and our error code `token_escalation`. A
presented token with a caveat that widens anything, or a signature that does not verify, is refused
with 401 `token_invalid`, and a request outside a child's prefix with 403 `token_prefix`. Upstreams
must still see who acted: for a child, `X-GK-Principal` is `token:<root jti>/<label>`, with the
label of the first caveat that has one. In every other respect a child is its parent's credential,
the limits it counts against included. Children minted the old way stop working.
