# AdminAPI

Function `mv-admin` (`services/admin/`), component `deploy/components/admin_api.py`. The tenant
console's API: account management calls it through `mvctl` (`tools/console/`). Bodies and answers
are in docs/runbooks/console.md, "AdminAPI"; the decision is ADR 0015.

Every request carries the operator in `X-Operator` (`services/admin/operators.py`); every change
carries a `reason`, may carry `expect` (the value the caller saw), and is written with its audit entry
in one transaction (`common/audit.py`). A change answers with the attributes it changed and its audit
entry, or `unchanged`.

| Route | Handler | Success | `mvctl` |
|---|---|---|---|
| `GET /plans` | `tenant_routes.list_plans` | `200` | `tenants plans` |
| `GET /tenants` | `tenant_routes.list_tenants` | `200` | (console listing; `mvctl tenants list` reads the table itself) |
| `POST /tenants` | `tenant_routes.create_tenant` | `201` | `tenants create` |
| `GET /tenants/{id}` | `tenant_routes.show_tenant` | `200` | (`mvctl tenants show` reads the table itself) |
| `PUT /tenants/{id}/name` | `tenant_routes.rename` | `200` | `tenants rename` |
| `PUT /tenants/{id}/plan` | `tenant_routes.set_plan` | `200` | `tenants set-plan` |
| `PUT /tenants/{id}/quota` | `tenant_routes.set_quota` | `200` | `tenants set-quota` |
| `GET /tenants/{id}/contract` | `contract_routes.show` | `200` | `contracts show` |
| `PUT /tenants/{id}/contract/signed` | `contract_routes.set_signed` | `200` | `contracts signed` |
| `PUT /tenants/{id}/contract/clauses/{name}` | `contract_routes.set_clause` | `200` | `contracts set` |
| `DELETE /tenants/{id}/contract/clauses/{name}` | `contract_routes.remove_clause` | `200` | `contracts remove` |
| `GET /keys` | `key_routes.list_keys` | `200` | `keys list` |
| `GET /tenants/{id}/key` | `key_routes.show` | `200` | `keys show` |
| `PUT /tenants/{id}/key` | `key_routes.register` | `200` | `keys register` |
| `GET /tenants/{id}/watermark` | `watermark_routes.show` | `200` | `watermarks show` |
| `PUT /tenants/{id}/watermark` | `watermark_routes.use` | `200` | `watermarks use` |
| `DELETE /tenants/{id}/watermark` | `watermark_routes.clear` | `200` | `watermarks clear` |
| `GET /tenants/{id}/watermark/images` | `watermark_routes.images` | `200` | `watermarks images` |
| `POST /tenants/{id}/watermark/images` | `watermark_routes.upload` | `201` | `watermarks upload` |
| `GET /tenants/{id}/history` | `history_routes.tenant_history` | `200` | `tenants history`, `contracts history` |
| `GET /audit` | `history_routes.by_operator` | `200` | `tenants activity` |

## What the console never does

These are refusals by design, not missing features (ADR 0015):

- write `used_bytes` (`common/audit.py` `PROTECTED`), or a whole tenant record;
- interpret a contract clause, trim or reflow its wording;
- create, change or remove a KMS key, or register one on a tenant that has stored anything;
- delete a tenant.

## Codes

| Status | Codes |
|---|---|
| 400 | `bad_tenant_id`, `bad_name`, `unknown_plan`, `bad_quota`, `quota_required`, `no_plan_quota`, `bad_date`, `bad_clause_name`, `bad_clause_text`, `bad_alias`, `bad_sha256`, `bad_image`, `bad_limit`, `bad_operator`, `operator_required` (`GET /audit` without `operator`), `reason_required`, `bad_reason` |
| 401 | `operator_required` (no `X-Operator`) |
| 404 | `unknown_tenant`, `unknown_clause`, `unknown_key`, `unknown_image`, `no_route` |
| 409 | `stale`, `tenant_exists`, `quota_below_usage`, `key_not_enabled`, `key_not_usable`, `key_in_use`, `tenant_has_assets`, `key_already_registered` |
