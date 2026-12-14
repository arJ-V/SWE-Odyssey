# Runbook: customer accounts in the console

The console's customers admin (`/api/v1/staff/customers`, `StaffConsole::CustomerAdmin`, ADR 0011). Every
change is the customer's own audited update with the staff key as its actor.

## Find a customer

`GET /staff/customers?q=` matches an account code exactly or the start of the name the store trades under;
filters `region`, `status`, `partner`, `on_hold`. `GET /staff/customers/:id/activity` shows its recent history:
account changes, orders, keys, holds and letters.

## Open an account

`POST /staff/customers` with the account details. New accounts usually arrive from the ERP's weekly export
instead (runbook `erp-import.md`); open one by hand only when the ERP cannot wait, and tell finance, since the
next import will take the ERP's values for the fields it owns.

## Change an account

`PATCH /staff/customers/:id`. Credit limits go through credit control (`/staff/customers/:id/credit_limit`,
runbook `credit-holds.md`), not this form.

## Close an account

`POST /staff/customers/:id/close` `{"reason"}`. Refused while the customer owes money or has orders not yet
shipped or cancelled: the answer says which. Closing revokes the customer's keys and pauses its partner
endpoint.

## Reopen an account

`POST /staff/customers/:id/reopen`. The account is active again; keys are issued afresh (runbook
`api-keys.md`), and the partner endpoint is resumed by hand if the partner wants it.
