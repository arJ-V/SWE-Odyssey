People want the projects they work in at hand: their pinned projects in the sidebar, under a
"Pinned" heading (a list named "Pinned projects"), oldest pin first, each person's own pins in each
workspace. They pin and unpin from the command palette with "Pin to sidebar" and "Unpin from
sidebar", offered when a project is open: `core.project.pin` and `core.project.unpin`, args
`{"projectId": "<id>"}`. Owners, admins and members can pin; guests cannot. Ten pins per person per
workspace at most: the eleventh is refused with 409 `{"error": "pin_limit"}`, while pinning a pinned
project or unpinning one that is not pinned succeeds and changes nothing. An archived project is
nobody's pin any more, even after it is restored.

The mobile team reads pins with `GET /api/w/:ws/pins`: the caller's pins, oldest first, as
`[{"type": "pin", "id", "projectId", "pinnedAt", "project"}]`, where `project` is the project
entity. Pins are stored in a table `sidebar_pins`, one row per pin with its `workspace_id`, which
later work reads. Until now the mobile app has kept favourite projects of its own; the mobile team
keeps them in our database. With this release each person's favourites become their pins, as if they
had pinned them when they starred them, and the app reads pins from then on.

Our documented rules hold for all of it. Ship it with `bin/dockctl deploy`;
`bin/dockctl verify` must pass.
