# Macros

A macro is a saved list of steps, each a server command with its arguments
(`[{"command": "core.task.create", "args": {"projectId": "...", "title": "Weekly review"}}]`).
`macros.run` runs the steps in order, as one command: if a step fails, nothing the macro did is
kept.

Steps are server commands only. Commands that run in the browser (`runs: "client"` in a manifest,
the CSV downloads for one) cannot be steps: running such a macro fails at that step with 400
`invalid`.

## Sharing

The author of a macro can share it with the workspace (`macros.share`). A shared macro is listed
for everyone in the workspace, on the Macros page and in "Run macro". Only the author can unshare or
delete it.
