# A clean tree for the gate's tests

The smallest repository `bin/dockctl verify` passes: one permission map, one route, one repository,
one extension with one command, the client's key families and one view. `tools/dockctl/test/gate.test.mjs`
copies it to a temporary directory, generates its registries (`dockctl gen`), breaks one thing and
checks that the rule for that thing, and only that rule, reports it. Nothing here is built or run.
