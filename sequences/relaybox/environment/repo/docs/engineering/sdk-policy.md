# The customer SDKs

Three SDKs verify our signatures: Go (`sdk/go/relaysig`), Python (`sdk/python/relaysig`), TypeScript
(`sdk/ts/relaysig`). Customers depend on them; finance's receiver uses the Python one.

## One specification, one set of vectors

docs/signing.md is the specification. `sdk/go/relaysig/testdata/vectors.json` is the test of it: every
vector gives a request and the canonical string and signature it must produce. `pkg/signing` (what we
send) and all three SDKs (what customers verify) must reproduce every vector; `relayctl verify`
(H3-vectors) runs all four.

A change to signing starts with vectors (`tools/vectorgen new`), then the code. A vector is never edited
or removed once released: receivers in the field verify requests the old way until they upgrade.

## Versions

The SDKs share a version number. A change to verification is a minor version; a breaking change to an
SDK's API is a major version and is avoided. Each SDK supports the last two language versions in
mainstream support (Go, Python), and Node from 22.6 (it runs from source with type stripping).

## No dependencies

The SDKs use their language's standard library only. A customer's receiver should not pull in a
dependency tree to check an HMAC.

## Helpers

Each SDK ships a helper to sign requests in the customer's own tests (Go `SignRequest`, Python
`relaysig.testing.signed_headers`, TypeScript `signedHeaders`) and a middleware for common servers. The
helpers sign exactly as relaybox does; their tests verify with the SDK's own verifier.
