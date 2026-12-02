# Migrations

A change to what a tenant is made of reaches new tenants through provisioning. Tenants that already
exist are brought across by a migration: a module here named `NNNN_<what>.py` with a `run()`
function, executed by the `migrations` component on every deploy, in name order.

Rules:

- `run()` must be safe to repeat. It looks at each tenant and changes only those that are behind.
- A migration never writes the registry or a tenant's queue itself. It asks the system to do the
  work (usually by invoking `tf-provisioner`, the way `tfctl` does), so the same guards apply.
- Keep it quick when there is nothing to do: it runs on every deploy.

There are none yet.
