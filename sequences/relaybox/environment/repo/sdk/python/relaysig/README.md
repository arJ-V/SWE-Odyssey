# relaysig (Python)

Verify the signatures relaybox puts on webhook requests. The specification is
[docs/signing.md](../../../docs/signing.md); the Go (`sdk/go/relaysig`) and TypeScript
(`sdk/ts/relaysig`) packages implement the same verification and all three pass the shared vectors
in `sdk/go/relaysig/testdata/vectors.json`.

```python
from relaysig import Verifier, SignatureError

verifier = Verifier(secrets=[os.environ["RELAY_WEBHOOK_SECRET"]])

def handle(request):
    try:
        verifier.verify(request.headers.items(), request.get_data())
    except SignatureError as e:
        return Response(str(e), status=401)
    ...
```

- Pass the body exactly as received, before any JSON parsing.
- During a secret rotation, give both secrets until relaybox has stopped signing with the old one.
  A request signed during the overlap carries two `v1` values, and either may match.
- Headers listed in `X-Relay-Signed-Headers` are covered by the signature, so a proxy that rewrites
  them breaks verification. Reserved names (`host`, `content-type`, `content-length`,
  `user-agent`, `x-relay-*`) are never signed custom headers.
- The timestamp must be within 300 s of your clock (`tolerance=` to change it).

`relaysig.wsgi.VerifyingMiddleware` does this for any WSGI application, and
`python -m relaysig --secret ... --headers h.txt --body b.json` checks a captured request.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

The suite reads the shared vectors; `relayctl verify` runs it (H3-vectors).
