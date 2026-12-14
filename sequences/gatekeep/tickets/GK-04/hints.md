- Credentials become principals in the auth slot; a principal's kind, label, tenant, scopes and
  identity drive policy, the tenant slot, the limit keys and the header the proxy sends.
- Route-layer rules match principal kinds (`token:*`, `key:*`); a new kind is something no bundle
  names, and the gateway's compiler refuses rules naming kinds no credential produces.
- The `principal` limit key is the principal's identity, and the proxy has been sending the same
  identity as `X-GK-Principal`; changing one for the header changes the other.
- Token expiry is business time (`clock::now()`), and paths are canonical (ADR 0004) by the time the
  auth slot sees them.
- Children minted the old way are root-format tokens with a `par` claim; production holds 31 of them
  (`gk.token_children`, four with scopes their parent lacks). Data a release depends on ships as a
  migration (ADR 0011), never as a console write on a workstation's copy.
- A tenant's rotated-out key keeps verifying the tokens it signed (ADR 0002, "Keys"); many
  production roots are signed with one, and their children must work too (a child carries no root
  signature: the gateway finds the key whose chain ends in the child's).
- Access records name the actor as upstreams see it (`X-GK-Principal`, ADR 0010).
- New error codes are taxonomy entries, deployed with config.
- The partner SDKs (`sdk/python/gktoken`, `sdk/ts/gktoken`) mint children through the child endpoint
  today; their `attenuate(token, caveat)` must build the new format offline (HMAC-SHA256 keyed by the
  signature the caveat replaces, so a child carries only the last one; the TypeScript SDK has Web Crypto, no Node types), and the shared vectors and
  suites follow (`sdk/test.sh`).
