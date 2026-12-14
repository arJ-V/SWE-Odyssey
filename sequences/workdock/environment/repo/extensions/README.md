# Extensions

Each extension is a directory here with `manifest.json`, `server.ts` (registered by the API's
extension host) and `client.ts` (registered by the client's loader). `docs/runbooks/new-extension.md`
says how to add one; `bin/dockctl gen` regenerates the registries after any manifest change.

| Extension | What it does |
|---|---|
| `core` | Built in. Rename, archive and restore projects; create tasks; go to a project |
| `labels` | Coloured labels on tasks |
| `export-csv` | Download a project's or the workspace's tasks as CSV |
| `standup` | Post yesterday's finished work as a task |
| `macros` | Saved sequences of commands, private or shared (`macros/README.md`) |

`package.json` and `tsconfig.json` here build every `*/server.ts` into `dist/` for the API
(`@workdock/extensions/<id>/server.js`); client files are bundled by the client's build.
