# gktoken (Python)

Inspect gatekeep tokens and mint narrower children of them. Python 3.9+, standard library only.
The API, the caveat's fields and the errors are the TypeScript SDK's (`../../ts/gktoken`); see
`../../README.md` for both.

```python
import gktoken

info = gktoken.inspect(token)            # TokenInfo: kind, tenant, jti, sub, scopes, exp, prefix, parent
info.expired()                           # by this machine's clock; the gateway uses its own

child = gktoken.attenuate(token, {"scopes": ["orders:read"], "label": "nightly-report"})
client = gktoken.Client("https://api.gatekeep.example", timeout=5)
child = client.attenuate(token, gktoken.Caveat(prefix="/t/t-acme/orders/2026", expires_in=600))
```

Errors are `gktoken.GkTokenError` with a `code`: `token_invalid` (not a token), `caveat_invalid`
(refused before anything is sent), the gateway's own code for a refusal (`GatewayError` also has
`status` and `correlation_id`; quote the id to support), `gateway_unreachable` or `bad_response`.

## Tests

```
python3 -m unittest discover -s tests -t .
```

`tests/test_live.py` runs against a gateway when `GK_LIVE_GATEWAY` and `GK_LIVE_TOKEN` are set.
