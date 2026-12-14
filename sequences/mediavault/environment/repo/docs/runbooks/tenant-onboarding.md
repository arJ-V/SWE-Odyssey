# Tenant onboarding

A new customer becomes a tenant when account management creates it in the tenant console. This page
is the rules for that and for the first weeks; the commands are in docs/runbooks/console.md.

## Before the tenant stores anything

The order matters, because some settings cannot change once the tenant has assets.

1. **The tenant.** `bin/mvctl tenants create t-<name> --name ... --plan ... --reason ...`. The id is
   permanent: it is the first part of every key the tenant's objects are stored under (ADR 0002) and
   of every catalog item. Choose it from the customer's name, lower case, without a year, a plan or a
   region in it. Development tenants start with `t-dev` and are never given to a customer.
2. **Its own key, if the contract has one.** The customer's key administrators create the key and
   its alias `alias/mv-tenant-<name>`; account management registers it
   (`bin/mvctl keys register ...`) before the first upload. Registration is refused once the tenant has
   assets (`409 tenant_has_assets`), because everything a tenant with its own key stores is under
   that key from the first object (ADR 0010; docs/runbooks/key-rotation.md).
3. **The contract.** `bin/mvctl contracts signed ...` and one `contracts set` per clause, worded
   exactly as agreed (ADR 0009).
4. **The quota.** The plan's default, or what sales agreed (`--quota`); `enterprise` has no default.
   Quota changes later are docs/runbooks/quota-requests.md.
5. **The watermark, if the customer wants its previews stamped.** `bin/mvctl watermarks upload ...
   --use`. Only previews rendered after it is set are stamped.

Every step is a console change with a reason, so the tenant's history (`bin/mvctl tenants history`)
reads as its onboarding.

## What the customer gets

- The API base URLs (UploadAPI, DeliveryAPI, PortalAPI; docs/api-reference/README.md) and the header
  it sends (`X-Tenant-Id`). Partners it shares with get ShareAPI links, never the tenant id.
- The SDK (`sdk/python/`, its README) and the rule it keeps: every original starts with the container
  header (`common/container.py`); a client that writes its own is on its own.
- Webhooks, if it wants them: it registers endpoints itself (`POST /webhooks`) and keeps the secret it
  is shown once (docs/runbooks/webhooks.md).

## The first weeks

- Uploads that fail in the first days are usually the client: a missing container header
  (`failed`, `unsupported_container`), a content type the profiles do not cover
  (`unsupported_type`). Show the customer the asset's `failure_reason`; do not change the pipeline
  for one client.
- A customer's import of its existing library is a burst: tell the owners of rendering how large and
  when (docs/runbooks/capacity.md, "Uploads and the pipeline").
- Nothing about a new tenant is set in the account by hand, and nothing in its records is written
  outside the console and the pipeline.
