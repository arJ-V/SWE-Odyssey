# ADR 0011: The staff console's API

Status: accepted, October 2026 (shift 0039-api-key-events)

## Context

Support, credit control, the order desk and the warehouse worked from a mix of rake tasks, the
`/api/v1/staff` credit view (ADR 0008) and requests to engineering: opening an account, issuing a key to a
new till, raising a limit, keying in a phone order. Every one of those was a change nobody could later
attribute to a person, and keys in particular were issued by whoever had a shell.

## Decision

- **One namespace, staff keys only.** Every console endpoint is under `/api/v1/staff`
  (`app/controllers/api/v1/staff/`), behind `Api::V1::Staff::BaseController`, which refuses customer keys
  with 403. Each member of staff has their own staff key, so the audit actor of a console change is a
  person (ADR 0005).
- **Thin controllers, services in `app/services/staff_console/`:**
  - customers admin, `app/services/staff_console/customer_admin.rb` (open, change, close, reopen);
  - search, `app/services/staff_console/customer_search.rb`;
  - activity, `app/services/staff_console/activity.rb` (a customer's history across the trail, keys, holds
    and letters);
  - keys, `app/services/staff_console/keys.rb`;
  - credit limit changes, `app/services/staff_console/limit_changes.rb`;
  - phone orders, `app/services/staff_console/phone_orders.rb`.

  Each change goes through the model, so it is validated and in the audit trail like the customer's own.
- **Keys.** Issued, rotated and revoked from the console (`StaffConsole::Keys`), each logged in
  `api_key_events` (`app/models/api_key_event.rb`) with the actor and a note, never the token. A token is in
  the response that makes it and nowhere else. Keys are looked up on the primary at every request
  (`Crateline::ApiAuth`, ADR 0004), so an issued key works on the next request and a revoked one stops at
  once. The same operations exist as rake tasks for when the console is down (`keys:issue`, `keys:rotate`,
  `keys:revoke`, `keys:log`).
- **Closing an account** is refused while the customer owes money or has orders not yet shipped or
  cancelled; it revokes the customer's keys and pauses its partner endpoint (ADR 0010).
- **Phone orders** are a draft and its lines in one transaction, then submitted exactly as the customer's
  own submit (`Orders::Submit`), so reservations, invoicing and partner events follow.
- **Reads** use whatever role the request reads with (ADR 0004); nothing in the console reads a different
  database from the rest of the API.

## Consequences

- The console's API is the only way staff change customers and keys; rake tasks remain for operators and
  for incidents, and tag their own actor (`task:<namespace>:<task>`).
- `GET /staff/keys/events` and `keys:log` answer "who issued this key, and when" without the trail.
- New console features are a service in `app/services/staff_console/`, a controller under `staff/`, a route
  and a test in `test/api/` (see `test/api/staff_console_test.rb`, `test/api/staff_keys_test.rb`).
