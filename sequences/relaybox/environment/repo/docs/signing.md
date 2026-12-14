# Signing webhook requests

Every request relaybox sends to a receiver is signed, so the receiver can check that it came from
us and was not changed on the way. The customer SDK `sdk/go/relaysig` implements verification;
`pkg/signing` produces the signatures. Both must reproduce the shared test vectors in
`sdk/go/relaysig/testdata/vectors.json`.

## Headers of a request

| Header | Value |
|---|---|
| `X-Relay-Delivery` | the delivery's id |
| `X-Relay-Event` | the event's id |
| `X-Relay-Event-Type` | the event's type |
| `X-Relay-Attempt` | the attempt's number, from 1 |
| `X-Relay-Signed-Headers` | the names of the headers the signature covers, lower-case, comma-separated; absent when there are none |
| `X-Relay-Signature` | `t=<t>,v1=<hex>[,v1=<hex>...]` |

`Content-Type` is `application/json`; the body is the event's JSON body as ingested.

## Canonical string v1

```
v1\n<delivery id>\n<t>\n<signed header lines>\n\n<hex sha256 of body>
```

- `t` is the platform time at signing, in Unix seconds (ADR 0007).
- The signed header lines are one line per header listed in `X-Relay-Signed-Headers`:
  `<lower-cased name>:<value with surrounding whitespace removed>`, sorted, joined with `\n`. With
  no signed headers the block is empty, and the string has three `\n` in a row.
- Each `v1` value is the hex HMAC-SHA256 of the canonical string under one secret of the endpoint.

## Signed headers

A header added to a request for the customer (a custom header) is signed: its name is listed in
`X-Relay-Signed-Headers` and its line is in the canonical string. Names are case-insensitive and
always listed and signed lower-case. Reserved names cannot be custom headers: `host`,
`content-type`, `content-length`, `user-agent` and every `x-relay-*`.

## Verifying

A receiver:

1. reads `t` and the `v1` values from `X-Relay-Signature`;
2. rejects the request when `t` is more than 300 s from its own clock;
3. rebuilds the canonical string from `X-Relay-Delivery`, `t`, the headers listed in
   `X-Relay-Signed-Headers` and the body as received;
4. accepts the request when any `v1` matches the HMAC under any secret it holds.

Several `v1` values allow a receiver to hold more than one secret at a time.

## History

v0 (until 2024) signed the body alone, base64, in `X-Relay-Signature-V0`; `pkg/signing/legacy.go`
keeps that function for support cases. Nothing sends v0 signatures any more.
