# relaysig: verify relaybox webhooks (Go)

The customer SDK. Receivers use it to check that a webhook came from us and was not changed on
the way.

```go
body, _ := io.ReadAll(r.Body)
if err := relaysig.Verify(r.Header, body, []string{secret}, time.Now()); err != nil {
    http.Error(w, "bad signature", http.StatusUnauthorized)
    return
}
```

- `secret` is the endpoint's signing secret (`whsec_...`), shown once when the endpoint is created.
- Pass every secret you currently accept. A request carries one `v1` signature per secret we sign
  with, and passes when any of them matches any of yours.
- The signature's timestamp must be within 300 s of your clock.
- Headers listed in `X-Relay-Signed-Headers` are covered by the signature; a request whose listed
  header is missing or changed fails.

The format is defined in `docs/signing.md` of the relaybox repository; `testdata/vectors.json`
holds the shared test vectors, which the sender (`pkg/signing`) must reproduce as well.

`cmd/relaysig-verify` checks one recorded request from the command line (JSON on stdin).
