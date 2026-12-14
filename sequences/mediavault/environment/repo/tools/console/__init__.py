"""The tenant console's commands for `mvctl`: tenants (create, rename, plan, quota, history),
contracts, keys and watermarks.

Each module here that does not start with `_` is one `mvctl` command. It names the words it
handles (`COMMAND`, and `ACTIONS` when `mvctl` itself already has the command, as it has
`tenants list|show`) and has `main(argv)`. `bin/mvctl` offers every such module its arguments
before its own parser runs. The commands call the AdminAPI (services/admin); they never write a
table themselves. See docs/runbooks/console.md.
"""
