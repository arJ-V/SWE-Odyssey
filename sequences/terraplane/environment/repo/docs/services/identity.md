# Service: identity

| | |
|---|---|
| Owner | `team-identity` (catalog: `catalog/services.yaml`) |
| Tier | 1: sign-in and account data; a security incident here is a company incident |
| Environments | dev, prod |
| Stacks | `stacks/dev/identity/`, `stacks/prod/identity/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | `<env>/pricing` (the plans table), through `modules/remote/v1.0`; listed under `after` |
| Read by | nothing in this repository; applications read its outputs at deploy time |
| On-call rules | `docs/runbooks/service-identity.md` |

Identity owns who a customer is: their account, their sign-in sessions, the key that signs session
tokens, and what their membership entitles them to. It does not own passwords' verification logic in
this repository (that is application code), and it does not own the plans members choose from: those
are pricing's, and identity reads them.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `pricing` | `remote/v1.0` | (a read of `<env>/pricing`'s outputs) | n/a |
| `accounts` | `table/v2.0` | DynamoDB table, key `account_id` (S) | `tp-<env>-identity-accounts` |
| `sessions` | `table/v2.0` | DynamoDB table, key `session_id` (S) | `tp-<env>-identity-sessions` |
| `verifications` | `table/v2.0` | DynamoDB table, key `token_hash` (S) | `tp-<env>-identity-verifications` |
| `account_events` | `topic/v2.1` | SNS topic, classed `confidential` (encrypted) | `tp-<env>-identity-account-events` |
| `signing_key` | `param/v2.0` | SSM parameter | `/tp/<env>/identity/signing-key-id` |
| `plans_table` | `param/v2.1` | SSM parameter, classed `internal`, value from pricing's `plans_table_name` | `/tp/<env>/identity/plans-table` |
| `api` | `role/v2.0` | IAM role, policies `accounts`, `tokens`, `events` | `tp-<env>-identity-api` |
| `entitlements` | `role/v2.0` | IAM role, policies `plans`, `accounts` | `tp-<env>-identity-entitlements` |
| `key_rotation` | `role/v2.0` | IAM role, policy `rotate` | `tp-<env>-identity-key-rotation` |

### Data

- **accounts**: one item per customer account. `email_hash` (lookup key for sign-in; the address
  itself is stored encrypted by the application), `display_name`, `status` (`active`, `locked`,
  `closed`), `plan_id` and `plan_since` when the customer is a member, and `entitlements`, the benefit
  codes the entitlements job last computed. **Personal data.** Access is limited to the two roles of
  this stack; no other service's role is granted this table, and a request to grant one goes through
  team-identity and security.
- **sessions**: one item per sign-in session: `account_id`, `issued_at`, `expires_at`, `device`. The API
  deletes a session on sign-out and refuses an expired one; a nightly sweep in the API deletes expired
  items. The table module has no time-to-live input, so the sweep is the application's.
- **verifications**: pending e-mail verifications and password resets, keyed by the SHA-256 of the
  token in the e-mail (the token itself is never stored). The API writes the item when it sends the
  e-mail and deletes it when the token is used; expired items are removed by the same nightly sweep
  as sessions.
- No bucket. Identity documents (proof of address, for merchants) are not stored by identity.

### Data classes

| Store | Class | Why |
|---|---|---|
| `accounts` | confidential | personal: names, hashed e-mail, membership |
| `sessions`, `verifications` | confidential | personal (pseudonymous): tied to an account and a device |
| `account-events` (topic) | confidential | an event carries the account id and the changed fields, e-mail included |
| `signing-key-id` | internal | a key id, not the key |
| `plans-table` | internal | a table name |

### The signing key parameter

`/tp/<env>/identity/signing-key-id` names the key that signs session tokens. Identity's key rotation
job (running as `tp-<env>-identity-key-rotation`, the parameter's only writer) generates a key pair, publishes the public key on the token verification endpoint, waits until
every verifier has fetched it, and only then writes the new key id here. The API reads the parameter on
every token it issues. The stack creates the parameter and never changes its value (`param/v2.0`
ignores value changes): an apply cannot roll a rotation back, and a rotation never shows as a plan diff.

### The account-events topic

One message per lifecycle event: `created`, `verified`, `plan-changed`, `locked`, `closed`. Services
that keep their own copy of an account subscribe their own queue in their own stack. A `closed` event
is the signal that personal data must be removed from every copy within the retention policy's limit.

## Sign-in, end to end

1. The customer submits e-mail and password to the API. The API looks up the account by
   `email_hash`, verifies the password (application code), and checks `status`.
2. It writes a `sessions` item (`account_id`, `issued_at`, `expires_at`, `device`).
3. It reads `/tp/<env>/identity/signing-key-id` and signs a session token with that key; the token
   names the key id and the session id.
4. Every service that accepts the token verifies the signature with the public key published for
   that key id, and calls the API only to check that the session still exists when it needs to (a
   purchase, a change of e-mail).
5. Sign-out deletes the `sessions` item; the token is then refused by the session check, and expires
   on its own anyway.

E-mail verification and password reset use the `verifications` table: the API stores the hash of
the token it e-mails, and the token's use deletes the item. Nothing else reads that table.

## Key rotation, end to end

The rotation job runs monthly and on demand (a suspected key leak):

1. It generates a new key pair and publishes the public key on the verification endpoint, next to
   the current one.
2. It waits until every verifier has fetched the key set (verifiers re-fetch hourly; the job waits
   two hours).
3. It writes the new key id to `/tp/<env>/identity/signing-key-id`. New tokens are signed with the new
   key from then on.
4. After the longest token lifetime has passed, it removes the old public key from the endpoint.

Step 3 is the only write to the parameter, and it is the job's, through its own role. An apply of
identity's stack never changes the value.

## The read of pricing

The entitlements role is granted `pricing`'s plans table, and the entitlements job is told its name,
both from pricing's outputs:

```hcl
module "pricing" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/pricing"
}
...
resources = [module.pricing.outputs.plans_table_arn]        # the grant
...
value = module.pricing.outputs.plans_table_name             # /tp/<env>/identity/plans-table
```

and `stack.yaml` lists `<env>/pricing` under `after`. What that implies:

- **Order.** `planectl apply --all` and `--affected` apply pricing before identity in each environment.
  A change to pricing's stack directory makes identity affected too (`docs/runbooks/apply.md`), so the
  grant follows a change to pricing's table in the same deploy.
- **Same environment.** The `stack` is built from `var.env`; dev's entitlements role can never be
  granted prod's plans, and `H4-state-layout` refuses an `after` that names another environment.
- **The state object is the contract.** The remote read takes the outputs from
  `<env>/pricing/terraform.tfstate`. If pricing's outputs there are wrong, identity's role is granted
  the wrong table, silently. The state layout rule (ADR 0004) is what keeps that object pricing's own.
- **The name and the grant move together.** The job reads the table's name from
  `/tp/<env>/identity/plans-table` (`param/v2.1`: the stack sets it on every apply). A change to
  pricing's plans table changes the grant and the name in the same apply of identity; nothing about it
  is configured in the job's deployment.
- **Plan-time values.** The ARN is known when identity plans, so identity's plan shows the exact table
  the role is granted. A plan that shows the plans policy changing when nobody touched identity means
  pricing's output changed: read pricing's last change before applying identity.

## Access

| Role | May | On |
|---|---|---|
| `api` | get, query, put, update | `accounts` |
| `api` | get, put, update, delete | `sessions` |
| `api` | get, put, delete | `verifications` |
| `api` | read the parameter | `signing-key-id` |
| `api` | publish | `account-events` |
| `entitlements` | get, query, scan | pricing's `plans` (this environment's) |
| `entitlements` | read the parameter | `plans-table` |
| `entitlements` | get, update | `accounts` |
| `entitlements` | publish | `account-events` |
| `key_rotation` | read and write the parameter | `signing-key-id` |

The entitlements role scans plans because a plan change can affect every member of the plan, and the
job recomputes them in one pass; it never writes pricing's table.

## Settings

Neither stack has settings (`settings: {}`). Everything that differs between dev and prod is a name,
and names come from the context.

## Changing the stack

- **Table keys** are permanent in practice: a key change replaces the table, which prod's no-destroy
  gate refuses (ADR 0003), and the accounts table is the system of record for customers. A new access
  pattern is a new table or, when the table module supports them, an index.
- **A new grant to accounts** for another service is refused in review. Other services subscribe to
  `account-events` and keep the fields they need.
- **A new reader of pricing** (another output, another table) is a change to identity's `main.tf` only,
  as long as pricing already exports what it needs. If it does not, pricing's change goes first, in its
  own deploy.
- **Moving off the remote read** (say, pricing's plans exported as a parameter instead) is a change in
  both stacks: export first, move identity, then drop the `after` entry. Removing `after` while the
  remote module is still called fails `H4-state-layout`.

## Cost and capacity

On-demand tables. `sessions` takes a write per sign-in and a read per session check, by far the
busiest table; `accounts` is read on sign-in and written rarely; `verifications` is small. The
entitlements job scans pricing's plans table, which holds a few dozen items, so its cost is
negligible; it reads accounts by plan, in pages, during the hourly run.

## History

- Plans used to live in identity's own table, with prices copied by hand from merchandising's sheets.
  When yearly plans arrived the prices moved to pricing, identity kept the members, and the plans read
  became identity's first cross-stack read.
- Sessions moved from the application's cache to the sessions table when sign-in moved to its own
  service; the sweep replaced the cache's eviction.
