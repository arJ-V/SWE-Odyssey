# Errors

The gRPC API answers with a status code and, for bad input, details (ADR 0005). Clients branch on the
code, show the message to people, and read details for fields.

| Code | When | Retry? |
|---|---|---|
| `INVALID_ARGUMENT` | a field is wrong; a `google.rpc.BadRequest` detail names each field by its path | no; fix the request |
| `NOT_FOUND` | the object does not exist, or is not visible to your key | no |
| `ALREADY_EXISTS` | creating something whose name is taken (a plan) | no |
| `PERMISSION_DENIED` | your key lacks the rpc's scope, or the object is another tenant's | no |
| `UNAUTHENTICATED` | no `x-relay-key`, or an unknown or revoked key | no; check the key |
| `FAILED_PRECONDITION` | the object's state does not allow it (a revoked key, a finished job) | no |
| `RESOURCE_EXHAUSTED` | paced (`Events.Import`); a `google.rpc.RetryInfo` detail says how long to wait | yes, after the delay, with the same request id |
| `UNAVAILABLE` | the server is restarting or overloaded | yes, with backoff and the same request id |
| `DEADLINE_EXCEEDED` | your deadline passed | yes, with the same request id; the first call may have succeeded |
| `INTERNAL` | a bug on our side; the message is generic and the details are in our logs | yes, a few times; then tell support with the time |

## Request ids

An idempotent rpc (`api/rpc_registry.yaml`) requires `x-relay-request-id`. A second call with the same
key, rpc and request id within 24 hours of platform time gets the first call's response, whatever
happened in between; it does not run again. Use one request id per logical operation and reuse it on
every retry of that operation.

A call that fails with `INVALID_ARGUMENT` stores nothing: a retry with the same id after fixing the
request runs normally.

## Field paths

Paths in `BadRequest` follow the request message: `subscription.endpoint_id`, `events[3].occurred_at`,
`update_mask`. The portal's problem documents use the same names in `field` (docs/api/portal.md).

## Examples

```
code: INVALID_ARGUMENT
message: invalid argument
details: BadRequest{field_violations: [{field: "endpoint.url", description: "not an http(s) URL"}]}
```

```
code: RESOURCE_EXHAUSTED
message: import acme-2025 is over its pace; retry in 2s
details: RetryInfo{retry_delay: 2s}
```
