# Rendering an asset again

`bin/mvctl rerender --asset <id>` puts a `ready`, `partial` or `failed` asset back into
`rendering` and runs the rendition machine for every profile that applies to it. It is a thin
wrapper: the work is the `rerender` action of the function `mv-ops`
(`{"action": "rerender", "asset_id": "..."}`), which answers `{"ok": true, ...}` or
`{"ok": false, "error": ..., "message": ...}`.

`--force` also accepts an asset that is already in `rendering`.

Watch the result with `bin/mvctl show-asset --asset <id>`: the record's `state` and the list of
executions with their status.
