# Key rotation

Two kinds of KMS key protect what we store: the content key, `alias/mv-content`, which the `keys`
component ensures (`deploy/components/keys.py`) and which encrypts the ingest bucket
(`deploy/buckets.yaml`, ADR 0006), the reports bucket (`deploy/components/billing.py`) and webhook
secrets (`common/webhook_store.py`); and tenants' own keys,
`alias/mv-tenant-<name>`, which customers bring and account management registers (ADR 0010,
docs/runbooks/console.md, "Keys"). The rules differ, because we own one and customers own the others.

## Rules for every key

- **Rotate by rotating, not by replacing.** KMS's automatic rotation gives a key new material and
  keeps its id, its alias and its ability to decrypt everything it ever encrypted. Nothing stored has
  to change and no grant does: our roles name keys by alias (condition `kms:ResourceAliases`), and
  every object records its key's id. Turning automatic rotation on is the whole procedure.
- **A key that has encrypted anything stays enabled.** Disabling it, or scheduling its deletion,
  makes every object, version and secret under it unreadable at once: uploads fail at the storage
  service, renders fail, delivery links answer an error from storage, exports stop at the first file.
  docs/postmortems/2026-01-kms-key-disabled-staging.md is what that looks like.
- **Aliases are not moved.** Pointing an alias at another key changes what new objects are
  encrypted with and leaves every existing object under the old key, so the library ends up under
  two keys with one name. A replacement key (below) gets its own decision and a release step, not an
  alias update.
- **The deploy never creates, changes or removes a tenant's key**, and never changes the content key
  beyond ensuring its alias exists (ADR 0010).

## The content key

Automatic rotation on the content key is the rule; check it with
`aws kms get-key-rotation-status --key-id <key id>`, the id that
`aws kms describe-key --key-id alias/mv-content` shows (this call does not take an alias).

Replacing the content key (a new key, for example after a suspected compromise) is a project, not a
shift's task: a new alias for the new key, buckets and roles granted both (ADR 0006), a release step
that copies every object and every version under the new key and records what it did, webhook
secrets sealed again (they are bound to their tenant and endpoint, `common/webhook_store.py`), and
the old key kept enabled until the step has finished in every environment.

## Tenants' keys

A tenant's key belongs to the customer: its key administrators create it, rotate it and may disable
it. Our part is narrower.

- **Rotation** is the customer's, through KMS's automatic rotation; nothing changes on our side. If a
  customer asks us to confirm, `bin/mvctl keys show <tenant>` shows what KMS says about the key.
- **Registration** happens once, before the tenant stores anything (`409 tenant_has_assets`
  otherwise), and a registered key is not changed through the console (`409 key_already_registered`).
  This is on purpose: every object of a tenant with its own key is under that key, and the console does
  not re-encrypt what is stored.
- **A customer who wants a different key** is asking for every one of its objects to be encrypted
  again. That is a release step written for that tenant, reviewed like code,
  with the old key kept enabled by the customer until the step has run everywhere. Account management
  agrees the timing with the customer first.
- **A customer who disabled its key** has revoked our access, which is its right. Its uploads and
  downloads fail until it enables the key again. On call confirms the key's state
  (`bin/mvctl keys list` shows every registered key and what KMS says about it), tells account
  management, and changes nothing.

## Checking

`bin/mvctl keys list`: every registered tenant key with `key_state`; anything but `Enabled` is
either a customer's decision or an incident. `aws kms list-aliases` shows every alias in the account;
an `alias/mv-tenant-*` that no tenant has registered is account management's to explain.
