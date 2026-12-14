# @relaybox/relaysig (TypeScript)

Verify the signatures relaybox puts on webhook requests. The specification is
[docs/signing.md](../../../docs/signing.md); the Go (`sdk/go/relaysig`) and Python
(`sdk/python/relaysig`) packages implement the same verification and all three pass the shared vectors
in `sdk/go/relaysig/testdata/vectors.json`.

```ts
import http from "node:http";
import { SignatureError } from "@relaybox/relaysig";
import { verifyRequest } from "@relaybox/relaysig/node";

http.createServer(async (req, res) => {
  try {
    const body = await verifyRequest(req, [process.env.RELAY_WEBHOOK_SECRET!]);
    handle(JSON.parse(body.toString("utf8")));
    res.writeHead(204).end();
  } catch (e) {
    res.writeHead(e instanceof SignatureError ? 401 : 400).end(String(e));
  }
}).listen(8080);
```

- Verify the raw body, before parsing JSON.
- During a secret rotation, pass both secrets; a request signed during the overlap carries two `v1`
  values.
- `verify` accepts Node's `req.headers`, a WHATWG `Headers`, or name/value pairs.

The package has no dependencies. Node 22.6 or later runs it from source (`--experimental-strip-types`),
and so do the tests:

```sh
node --experimental-strip-types --test test/*.test.ts
```
