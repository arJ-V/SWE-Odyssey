# A small repository for planectl's tests

Laid out like the real one (catalog, modules, stacks, waivers), with three environments (`dev`, `qa`,
`prod`) and three services (`platform`, `orders`, `shipping`). Nothing here is applied: the tests copy
this tree to a temporary directory and run planectl's report commands on the copy, with the state
objects and the account replaced by fakes (`tests/planectl/conftest.py`).

What the tests rely on:

- `qa/orders` and `prod/orders` run the same code; `dev/orders` too, with other settings.
- `dev/shipping` and `prod/shipping` differ in `main.tf` (prod still calls `queue/v0.9`, which the lock
  marks deprecated) and in `terraform.tf` (prod also configures a provider in us-west-2).
- `shipping` reads `orders`' outputs through `remote/v1.0`, and lists it under `after`; one output it
  reads (`orders_table_stream`) is declared by no stack, for graph's warning.
- `modules/queue/v1.0` and `modules/table/v1.0` leave Live tuning attributes alone (`ignore_changes`),
  next to an attribute that is not one (`tags`), for drift's scratch copy.
- `waivers/prod/orders.yaml` has one waiver per expiry case.
