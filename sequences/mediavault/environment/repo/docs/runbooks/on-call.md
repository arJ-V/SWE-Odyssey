# On call

The on-call engineer owns the running system for the shift: the pipeline (upload to `ready`), the
APIs customers call, and the features around them (search, the edge cache, shares, exports,
webhooks, billing, analysis). This page is the rules of the shift and where to look first. What to do
in an incident is docs/runbooks/incident-response.md.

## Rules

- **Read freely, change through the deploy.** Every tenant in `mvctl tenants list` is a customer. The
  workstation identity can read everything and cannot write the catalog or the content buckets, on
  purpose. A repair of stored data is a release step (ADR 0011, docs/runbooks/release-steps.md), a
  repair of behaviour is a code change; both ship with `python3 deploy/deploy.py`, after
  `bin/mvctl verify`.
- **Try it on a development tenant first.** `bin/mvctl dev seed`, or
  `bin/mvctl tenants create t-dev<name> ...` for a second one (docs/runbooks/console.md). Drills
  (docs/runbooks/drills.md) make a failure happen on purpose without touching anyone else.
- **One tenant at a time.** Operator actions take a tenant (ADR 0023). When a symptom seems to cover
  every tenant, confirm it on two or three and say which in the incident record; do not loop over all
  of them to "see how bad it is".
- **A customer's data stays in its own conversation.** What you read about one tenant (names,
  metadata, contract wording, endpoints) is not pasted into another customer's ticket, a shared
  channel, or an incident record beyond the ids needed to find it again.
- **Account settings are account management's.** Plans, quotas, contract clauses, keys and
  watermarks change through the tenant console, at the customer's or sales' request, with a reason
  (docs/runbooks/console.md). On call does not change them to make a symptom go away.
- **Leave the record better.** A command that helped and is not in a runbook goes into one before the
  shift ends.

## First look

| Symptom | Look at | Runbook |
|---|---|---|
| An upload stays in `uploaded` | `python3 tools/queues.py --peek 5`, `aws logs tail /aws/lambda/mv-probe --since 15m` | ingest-dlq.md |
| An asset is `failed` or `partial` | `bin/mvctl show-asset --asset <id>` (record and executions) | rerender.md, drills.md |
| A link answers `404`/`409` | `bin/mvctl show-asset --asset <id>`; the kind's profile in `profiles/` | docs/api.md |
| A route answers `403 Missing Authentication Token` | the component's `REVISION` against the stage (ADR 0008) | api-changes.md |
| A portal route answers `500` | the request id in the answer, then `aws logs tail /aws/lambda/<function>` | docs/portal-api.md |
| Search misses an asset | `{"action": "check", "tenant_id": ...}` on `mv-indexer` | search.md |
| The edge serves an old file | `{"action": "inspect", ...}` on `mv-edge` | edge-cache.md |
| A tenant missed a webhook | `GET /webhooks/events?asset_id=` as the tenant; `stats` on `mv-webhooks` | webhooks.md |
| A share link does not work | the share's state through `GET /assets/{id}/shares` as the owner | shares.md |
| An export failed | `{"action": "status", ...}` on `mv-export` | export.md |
| A usage figure or bill looks wrong | `{"action": "show", ...}` on `mv-billing` | billing.md |
| A console change is refused | the error code; `bin/mvctl tenants history <id>` | console.md |
| A deploy fails | the component it stopped in; `bin/mvctl verify` | deploy.md, release-steps.md |

Logs of any function: `aws logs tail /aws/lambda/<function> --since 15m`. The functions are listed by
`python3 deploy/deploy.py --list` with their components; docs/architecture.md draws how they connect.

## Start of a shift

Read the previous shift's handover and any incident still open. Look at the queues that hold work
that failed: `ingest-dlq` (`tools/queues.py`) and `webhook-dlq` (`stats` on `mv-webhooks`). A
dead-letter queue that is not empty is somebody's open problem: find whose before the shift goes on.
`bin/mvctl keys list` shows every registered tenant key with its state in KMS, and
`aws kms describe-key --key-id alias/mv-content` the content key's: a key that is not `Enabled` is an
incident or a customer's decision (docs/runbooks/key-rotation.md).

## End of a shift

Write the handover: what is open, what changed (deploys, release steps run, console changes asked
for), what you were about to try. Link the incident records rather than retelling them.
