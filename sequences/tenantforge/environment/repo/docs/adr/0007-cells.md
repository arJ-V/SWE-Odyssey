# ADR 0007: cells

Status: accepted

## Decision

Tenants are placed in cells so that a bad deploy or a noisy tenant hurts a fraction of customers.
A cell has settings under `/tf/cells/<cell>/`:

| Setting | Meaning |
|---|---|
| `status` | `open` or `closed` for placement |
| `worker-function` | the function the cell's tenant queues are mapped to |
| `visibility-timeout`, `max-receive-count` | timings of tenant queues in the cell |
| `batch-size` | batch size of the mappings in the cell |

Handlers read the settings of the tenant's cell (`tenancy/cells.py`) when they create its
resources. New tenants go to the cell named by `/tf/placement/default-cell`. There are two cells,
`a` and `b`; all tenants are in `a` today and nothing moves a tenant yet.
