At quarter end admins clean up dozens of projects. Let them tick projects in the project list (a
checkbox named "Select <project name>" on each row; what they tick stays ticked when they switch
between the Active and Archived tabs) and archive them all with "Archive selected projects" from
the palette, offered to and allowed for only the people who may archive projects.
Ship it as a new extension `bulk-archive` with the command `bulk-archive.archive`, args
`{"projectIds": [...]}`, 1 to 50 ids (anything else is 400 `invalid`). It answers
`{"archived": [<project ids>], "skipped": [{"projectId": <id>, "reason": <reason>}]}` in the order
given, with reason `not_found` (unknown, or in another workspace), `already_archived` or
`has_open_tasks`, and a toast says "Archived N, skipped M".

Every archived project ends up exactly as if it had been archived on its own, wherever it shows,
and a skipped one stays exactly as it was. The new extension is an extension like any other: our
house rules and the contracts earlier work recorded hold for it.

Until now admins sent support their clean-up lists, and support archived the projects for them,
without the checks the app makes when a project is archived on its own. Put that right with this
release: whatever support archived that archiving it on its own would have refused, because the
project still had open tasks in a workspace that blocks archiving those, is active again. The rest of
what support archived stays archived, and so does every other archived project.

Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.
