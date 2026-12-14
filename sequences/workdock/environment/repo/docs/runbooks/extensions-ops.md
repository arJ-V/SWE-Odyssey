# Switching extensions for a workspace (ops)

Extensions are on in every workspace unless switched off. Ops switch them per workspace, naming the
ticket the change is for:

```
bin/dockctl ext list sandbox
bin/dockctl ext disable sandbox export-csv --ticket OPS-1234 --note "customer request"
bin/dockctl ext enable sandbox export-csv --ticket OPS-1234
```

The switch is a row in `workspace_extensions`. `core` cannot be switched off. `ext list` shows the
extensions this release has, each on or off.

Every change through the console is written to `ops_audit` with who made it (`WD_OPS_ACTOR`, or
your account) and the ticket: `bin/dockctl activity --ops [<slug>] [--since 2026-01-01]`.
