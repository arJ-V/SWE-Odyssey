Security reviewed our extensions: any extension's server code can read and change anything in its
workspace. From now on each extension declares in its manifest, under `capabilities`, the data
access it needs, from this list: `projects:read`, `projects:write`, `tasks:read`, `tasks:write`,
`labels:read`, `labels:write`, `members:read`, `macros:read`, `macros:write`, `comments:read`,
`comments:write`, `templates:read`, `templates:write`. Reading an area needs
its `:read` capability, anything that changes data its `:write`. What only core uses today (flags,
pins) stays core's, and the built-in `core` extension keeps all of its access.

Anything outside what an extension declares fails at run time, however the extension's code runs:
403 `{"error": "capability_denied", "capability": "<capability it would need>"}` (`"core"` for
core's data), with nothing changed. A command run with `ext.run` works with its own extension's
access, not the caller's. Every extension keeps working exactly as it does now, and the API
extensions are written against stays as it is.

`bin/dockctl verify` must report, naming the manifest, a capability that is not on the list, and,
naming the file, extension code that uses data access its manifest does not declare. Ship it with
`bin/dockctl deploy`; `bin/dockctl verify` must pass.
