# ADR 0005: recorded resources

Status: accepted

## Decision

When a handler's `ensure` has brought a kind into existence it returns an entry describing exactly
what exists (URLs, ARNs, ids), and that entry is stored on the tenant's registry item under
`resources.<kind>`:

| Kind | Entry |
|---|---|
| `queue` | `url`, `arn`, `dlq_url`, `dlq_arn` |
| `mapping` | `uuid`, `function` |
| `parameters` | `path`, `count` (operators add parameters under the path later, so the path is the record) |
| `secret` | `name`, `arn` |
| `role` | `name`, `arn` |
| `api_key` | `id`, `usage_plan_id` |

Everything that later touches a tenant's resource takes it from the record: the API sends jobs to
`resources.queue.url`, the worker reads `resources.parameters.path`. Nothing outside the handlers
turns a tenant id into a resource name or looks a resource up by name; `tfctl verify` fails on it.

The two tenants on the shared queue have `{"mode": "shared"}` entries for the kinds they do not own.

## Why

Names are a convention; the record is a fact. Some ids cannot be derived at all (a mapping's UUID,
an API key's id). And a record that is complete is what lets `status` say whether a tenant is
whole.
