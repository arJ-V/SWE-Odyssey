# The tenant console

Account management keeps tenants in the tenant console: who the customer is, its plan and quota,
its contract, the key it brought and the watermark stamped into its previews. The console is the
AdminAPI (function `mv-admin`, component `admin_api`) and the `mvctl` commands that call it:
`mvctl tenants plans|create|rename|set-plan|set-quota|history|activity`, `mvctl contracts`,
`mvctl keys` and `mvctl watermarks`. `mvctl tenants list` and `mvctl tenants show` read the tenants
table directly and are not part of the console.

Every tenant in the console is a customer. Change one when the customer, sales or legal asked for
it, and say so in the reason: the reason is what the next person reads when they wonder why the
record looks the way it does. Try the commands on a development tenant first (`mvctl dev seed`, or
`mvctl tenants create t-dev<name> ...`).

## Who and why

Every AdminAPI request carries the operator in the `X-Operator` header. `mvctl` sends the value of
`MV_OPERATOR`, or `<user>@<host>` when it is not set. Every change carries a `reason` of at least a
few words, on one line. The change and an audit entry (operator, reason, the time, and each changed
attribute's value before and after) are written in one transaction (`common/audit.py`,
docs/adr/0015-console-audit.md); if either cannot be written, neither is.

```sh
export MV_OPERATOR=ana.lopez
bin/mvctl tenants history t-devbox                       # what changed on a tenant, newest first
bin/mvctl tenants history t-devbox --attribute quota_bytes
bin/mvctl tenants activity --operator ana.lopez          # what one operator changed, across tenants
```

## Changes made from an outdated view

The commands read the current value before they change it and send it along (`expect`). If
someone else changed the attribute in between, the AdminAPI answers `409 stale` and nothing is
written: read again, decide again. The same holds for a race the command could not see, because
the write itself is conditional on every attribute it changes.

## Plans and quotas

```sh
bin/mvctl tenants plans
bin/mvctl tenants create t-devnewco --name "NewCo (trial)" --plan team --reason "trial account, ticket 4411"
bin/mvctl tenants set-quota t-devnewco --quota 2GiB --reason "bought the 2 GiB add-on"
bin/mvctl tenants set-plan t-devnewco --plan studio --plan-quota --reason "upgraded to studio"
```

- A new tenant starts with its plan's default quota unless `--quota` is given; `enterprise` has no
  default, so an enterprise tenant is always created with the quota sales agreed.
- Changing the plan leaves the quota as it is, unless `--plan-quota` asks for the new plan's.
- A quota change writes `quota_bytes` and nothing else. `used_bytes` is the usage figure; the
  console shows it and compares a new quota with it, and never writes it, so a quota change never
  undoes what keeps usage (docs/runbooks/usage-report.md).
- A quota below what the tenant uses now is refused (`409 quota_below_usage`) unless
  `--allow-below-usage` is given; the tenant's uploads are then refused until it is under its quota.
- Sizes are bytes or binary units (`512MiB`, `8GiB`), so what is stored is exactly what was typed.

## Contracts

```sh
bin/mvctl contracts show t-devbox
bin/mvctl contracts set t-devbox payment_terms --text "Invoices in EUR; net 45 days" --reason "MSA section 7"
bin/mvctl contracts set t-devbox residency --file clause.txt --reason "data processing addendum"
bin/mvctl contracts remove t-devbox payment_terms --reason "renewed without it"
bin/mvctl contracts signed t-devbox 2026-11-30 --reason "countersigned copy received"
bin/mvctl contracts history t-devbox --clause payment_terms
```

A contract is `signed` (a date) and `clauses`: a short clause name (`a-z`, digits, `_`) to the
wording that was agreed (docs/adr/0009-tenant-contracts.md).

- The wording is the customer's, and the console keeps it exactly. It does not trim, reflow,
  correct or translate it. Wording that starts or ends with whitespace, or holds a line break or a
  control character, is refused instead (`400 bad_clause_text`), because two wordings that look the
  same in the console must be the same. `--file` takes the file's text less one final newline.
- One command changes one clause. The other clauses of the contract are not rewritten.
- The console does not read clauses. It does not know which clauses a feature acts on, and it
  shows no warning based on what a clause says. Where the system acts on a clause, the reading is
  written down in the repository next to the code that acts on it (ADR 0009). Changing the wording
  of a clause can therefore change what the system does for that customer: before you renew a
  contract with new wording, ask the owners of the code that reads it.

## Keys

```sh
bin/mvctl keys list
bin/mvctl keys show t-devbox
bin/mvctl keys register t-devbox alias/mv-tenant-devbox --reason "customer key, contract signed"
```

A tenant that brought its own key has `kms_alias` on its record, and everything stored for it is
encrypted with that key (docs/adr/0010-tenant-keys.md). The console registers a key; it never
creates one, and neither does the deploy. Account management creates the key and its alias with the
customer's key administrators, then registers it. Registration is refused when

- the alias does not resolve to a key (`404 unknown_key`), or the key is not an enabled symmetric
  encryption key (`409 key_not_enabled`, `409 key_not_usable`);
- another tenant has registered it (`409 key_in_use`);
- the tenant has already stored assets (`409 tenant_has_assets`): what it stored is under the
  default encryption, and the console does not re-encrypt stored objects;
- the tenant already has a different key (`409 key_already_registered`). A registered key is not
  changed or removed through the console.

## Watermarks

```sh
bin/mvctl watermarks show t-devbox
bin/mvctl watermarks upload t-devbox logo.png --use --reason "new brand guidelines"
bin/mvctl watermarks images t-devbox
bin/mvctl watermarks use t-devbox <sha256> --reason "back to the old logo for the festival"
bin/mvctl watermarks clear t-devbox --reason "customer no longer wants previews stamped"
```

A tenant with a watermark has `watermark` (`{"bucket", "key"}`) on its record; the preview handler
stamps that image's digest into every preview it renders for the tenant (docs/renditions.md).

- The record is the only statement of where the watermark is. The console reads it on every
  command and keeps no copy of it, so a watermark that is moved (by a release step, say) shows
  where it went.
- Images uploaded through the console are kept in the branding bucket, `mv-branding`, named by
  their SHA-256 under the tenant (`services/admin/branding.py`). The same file uploaded twice is
  stored once; any image a tenant had can be used again. Images of a tenant with its own key are
  stored under that key.
- `use` points the watermark only at an image in the console's store, uploaded for that tenant.
- `show` reports the size and SHA-256 of an image in the console's store. A watermark kept
  elsewhere is shown by location only.
- Only previews rendered after a change carry the new mark. Previews already stored keep the mark
  they were rendered with; `mvctl rerender --asset <id>` renders an asset's again.
- A watermark that cannot be read fails the preview of every new upload of the tenant. Check with
  `mvctl watermarks show` after any change.

## AdminAPI

REST API `AdminAPI`, stage `prod`, function `mv-admin`; reachable like the other APIs
(docs/api.md). Requests and answers are JSON; errors are `{"error": "<code>", "message": "<text>"}`.
Every request needs `X-Operator`; every request that changes something needs `reason` in its body.
A change answers `{"tenant_id", "changed": [<attribute paths>], "audit_entry", "tenant"}`, or
`{"tenant_id", "unchanged": true, "tenant"}` when there was nothing to change. A change request may
carry `expect`, the value the caller saw (`null`: nothing there); `409 stale` when it no longer is.

| Route | Body | Answer, errors |
|---|---|---|
| `GET /plans` | | `{"plans": [{"name", "title", "default_quota_bytes", "summary"}]}` |
| `GET /tenants` | | `{"tenants": [{"tenant_id", "name", "plan", "quota_bytes", "used_bytes", "created_at", "contract_clauses", "own_key", "watermark"}]}` |
| `POST /tenants` | `tenant_id`, `name`, `plan`, `quota_bytes` (optional except on enterprise), `reason` | `201 {"tenant_id", "audit_entry", "tenant"}`; `400 bad_tenant_id`, `bad_name`, `unknown_plan`, `bad_quota`, `quota_required`; `409 tenant_exists` |
| `GET /tenants/{id}` | | `{"tenant": <the record>}`; `404 unknown_tenant` |
| `PUT /tenants/{id}/name` | `name`, `reason` | a change |
| `PUT /tenants/{id}/plan` | `plan`, `apply_plan_quota`, `allow_below_usage`, `reason` | a change; `400 unknown_plan`, `no_plan_quota`; `409 quota_below_usage` |
| `PUT /tenants/{id}/quota` | `quota_bytes`, `allow_below_usage`, `reason` | a change; `400 bad_quota`; `409 quota_below_usage` |
| `GET /tenants/{id}/contract` | | `{"tenant_id", "signed", "clauses"}` |
| `PUT /tenants/{id}/contract/signed` | `signed` (`YYYY-MM-DD`), `reason` | a change; `400 bad_date` |
| `PUT /tenants/{id}/contract/clauses/{name}` | `text`, `reason` | a change; `400 bad_clause_name`, `bad_clause_text` |
| `DELETE /tenants/{id}/contract/clauses/{name}` | `reason` | a change; `404 unknown_clause` |
| `GET /keys` | | `{"keys": [{"tenant_id", "alias", "found", "key_id", "key_state", ...}]}` |
| `GET /tenants/{id}/key` | | `{"tenant_id", "kms_alias", "key"}` |
| `PUT /tenants/{id}/key` | `alias`, `reason` | a change; `400 bad_alias`; `404 unknown_key`; `409 key_not_enabled`, `key_not_usable`, `key_in_use`, `tenant_has_assets`, `key_already_registered` |
| `GET /tenants/{id}/watermark` | | `{"tenant_id", "watermark", "held", "image"}` (`image` only when `held`) |
| `PUT /tenants/{id}/watermark` | `sha256`, `reason` | a change; `400 bad_sha256`; `404 unknown_image` |
| `DELETE /tenants/{id}/watermark` | `reason` | a change |
| `GET /tenants/{id}/watermark/images` | | `{"tenant_id", "bucket", "images": [{"sha256", "content_type", "key", "bytes", "stored_at", "in_use"}]}` |
| `POST /tenants/{id}/watermark/images` | `content_type` (`image/png`, `image/jpeg`), `data` (base64, at most 512 KiB), `use`, `reason` | `201 {"tenant_id", "image": {"sha256", "bucket", "key", "bytes", "content_type", "reused"}}`, plus a change when `use`; `400 bad_image` |
| `GET /tenants/{id}/history` | query: `attribute`, `limit`, `before` | `{"tenant_id", "entries": [{"entry", "at", "operator", "action", "reason", "changes": [{"path", "before", "after"}], "details"}], "next"}` |
| `GET /audit` | query: `operator`, `limit` | `{"operator", "entries": [...]}` (each with its `subject`) |

Common errors: `401 operator_required`, `400 bad_operator`, `400 reason_required`, `400 bad_reason`,
`404 unknown_tenant`, `409 stale`, `404 no_route`.

## When something is off

- `403 {"message": "Missing Authentication Token"}`: the stage does not serve that route. Routes
  change with `REVISION` in `deploy/components/admin_api.py` (docs/runbooks/api-changes.md).
- `mvctl ...: not_deployed`: the AdminAPI is not in this environment;
  `python3 deploy/deploy.py --component admin_api`.
- An answer you did not expect: `aws logs tail /aws/lambda/mv-admin --since 10m`.
- The audit trail is the table `audit` (partition `subject`, sort `entry`; index `by-operator`).
  Read it with the history commands; nothing but the console writes it.
