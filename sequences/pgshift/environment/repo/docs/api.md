# Crateline API v1

Base path `/api/v1`. JSON in, JSON out.
The staff console, staff reports and partner events are in `docs/api-staff.md`.

## Authentication

`Authorization: Bearer <token>`. A customer key (`ck_...`) sees and changes its own customer's data
only; a staff key (`sk_...`) sees every customer. A new key works at once. Missing or unknown key: 401.

## Envelope and errors

Success: `{"data": ...}`; lists add `"meta": {"page", "per"}`. Errors:

```json
{"error": {"code": "validation_failed", "message": "Quantity must be greater than 0", "fields": {"quantity": ["must be greater than 0"]}}}
```

| Code | Status |
|---|---|
| `bad_request` | 400 |
| `unauthorized` | 401 |
| `forbidden` | 403 |
| `not_found` | 404 (also for another customer's records) |
| `conflict` | 409 (for example, changing an order that is not a draft) |
| `validation_failed` | 422, with `fields` |

Pagination: `?page=` (from 1) and `?per=` (default 50, at most 200).

## Resources

| Method and path | Notes |
|---|---|
| `GET /health` | No key. `{"status": "ok", "schema_version"}` |
| `GET /customers` | `?region=`, `?status=` |
| `GET /customers/:id` | With `outstanding_cents`, what the customer owes as of credit control's last balance refresh |
| `POST /customers` | Staff. `{"customer": {account_code, name, legal_name, email, region, status, credit_limit_cents}}` |
| `PATCH /customers/:id` | `name`, `legal_name`, `email`, `region`, `contact_name`, `contact_phone`; staff also `status`, `credit_limit_cents` |
| `GET /products`, `GET /products/:id` | Active products; `?q=` searches titles |
| `GET /orders` | Newest first. `?status=`, `?reference=`, `?placed_after=`, `?placed_before=` (ISO 8601), staff `?customer_id=`. Lists leave out the lines |
| `GET /orders/:id` | With `lines` |
| `POST /orders` | A draft: `{"order": {"reference"}}` (staff add `customer_id`) |
| `PATCH /orders/:id` | `reference` (not once invoiced) |
| `POST /orders/:id/submit` | Draft with at least one line; reserves stocked products' cases (422 `validation_failed` when one is short; the order stays a draft); queues the invoice |
| `POST /orders/bulk_cancel` | `{"ids": [...]}`: cancels the drafts and not yet invoiced submitted orders among them; answers the ids cancelled. Customer keys need the `bulk_cancel` flag |
| `GET /orders/:id/picking_list` | Staff (the warehouse) |
| `POST /orders/:id/lines` | `{"line": {product_id, quantity}}`, draft orders only |
| `PATCH /orders/:id/lines/:line_id`, `DELETE ...` | `quantity` |
| `GET /invoices` | Newest first. `?status=`, `?overdue=true`, `?issued_after=`, `?issued_before=` |
| `GET /invoices/:id` | |
| `GET /invoices/:id/pdf` | The invoice as `application/pdf`; records the download (`downloaded_at`) |
| `GET /audit_events?subject_table=&subject_id=` | The audit trail of one customer, order, invoice or product |
| `GET /reports/orders_by_region` | Staff. Orders, lines, revenue and top products by region and week since `?since=` (default 90 days). Read in one `REPEATABLE READ` transaction. Long-running: it reads every order since `?since=` |
| `GET /staff/customers/:id/credit` | Staff. Credit limit, status and the cached balance: `outstanding_cents`, `overdue_cents`, `available_cents`, `oldest_due_on`, `last_payment_on`, `refreshed_at` |
| `GET /staff/customers/:id/flags` | Staff. Every declared flag and whether it is on for the customer |
| `PUT /staff/customers/:id/flags/:name` | Staff. `{"enabled": true}` or `false`; 404 for an undeclared flag |

Orders and invoices embed their customer as `{"id", "account_code", "name"}`.
