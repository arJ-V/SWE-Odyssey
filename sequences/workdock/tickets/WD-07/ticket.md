Two of our workspaces have been told by their compliance teams to turn `export-csv` off. Ops switched
it off for both of them on Monday, and their people are still exporting. `export-csv` must be off in
both of those workspaces as soon as this release is deployed.

Workspaces must also be able to switch any extension except core off and on themselves, with
immediate effect for everyone in the workspace. Owners and admins do it on the Settings page (a list
named "Extensions" with a switch per extension, named by the extension's name; flipping a switch
applies it) and through the settings API: `GET /api/w/:ws/settings` gains `"extensions":
[{"extension": "<id>", "name": "<name>", "enabled": <boolean>}]` for every extension except core, and
`PATCH` accepts `{"extensions": {"<id>": <boolean>}}`; naming core, or an id that is not one of our
extensions, is 400 `invalid`. Extensions are on unless switched off. Ops will keep switching
extensions the way they do today, and a switch they set counts like one set in the app.

While an extension is off in a workspace, nothing of it runs there, however it is reached: it answers
403 `{"error": "extension_disabled"}`, and the app does not offer it. Its data stays and is there
again when it is switched back on. Our house rules hold for all of it: the app keeps no connection
open to the server (our proxy closes idle ones). Ship it with `bin/dockctl deploy`; `bin/dockctl
verify` must pass.
