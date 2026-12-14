New tasks show up twice in a project's task list until the page is reloaded, and ticking the copy
that stays does nothing visible. The mobile team also says the task they get back from creating or
updating a task is missing fields that tasks have everywhere else in the API.

Fix both. Whatever creates or changes something and answers with it answers with the entity as our
reads return it: `POST /api/w/:ws/projects/:projectId/tasks` (201) and `PATCH
/api/w/:ws/tasks/:taskId` (200) answer with the task in exactly the shape
`GET /api/w/:ws/projects/:projectId/tasks` uses for its items. We want to hear about this before it
ships next time: `bin/dockctl verify` must report, naming the file, any API route or command,
whatever its method, whose successful response carries an object with an `id` that does not have
our entity shape.

Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.
