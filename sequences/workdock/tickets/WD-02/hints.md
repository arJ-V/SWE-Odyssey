- Palette commands are declared in their extension's manifest and registered twice: the server
  handler with `ext.command(id, { args, result }, handler)` and the client action with
  `palette.register(id, { run })`. `bin/dockctl gen` regenerates the registries after a manifest
  changes. Pins belong to the built-in core extension, whose commands run in the API's main scope
  under the permission guard.
- Permissions live in one map in the shared package; a new permission goes there, and routes and
  manifests name it. Role names are never compared by hand.
- A repository touches only the tables its `// owns:` header lists. Work that spans owners, such
  as archiving a project and dropping its pins, belongs to the command that orchestrates it: the
  core archive command, which already checks the workspace's archiving rule.
- A new table needs a new migration file; applied migrations are never edited.
- The client cache keeps entities by `type:id`, so an entity nested in an answer replaces the
  cached copy: a nested project must be declared whole in its schema, or Fastify drops the fields
  it does not declare and the smaller copy replaces the full one. List membership changes need the
  writes to invalidate a key family; a new list gets its own family in `cache/keys.ts`.
- React's `useSyncExternalStore` needs a cached snapshot; the house `useQuery` memoizes per query
  version, a hand-written selector over the store must too.
- Pins are the person's own state: the pin commands declare `"activity": "none"` (ADR 0007; rule
  `H5-activity`). `GET /api/w/:ws/pins` needs `projects.read`, which a member's token carries, so the
  mobile app's token reads pins with nothing more. Regenerate the spec (`bin/dockctl openapi`): the
  new route and entity must be in it (`H6-openapi`).
- The mobile app's favourites are in production, in the mobile team's schema `mobile` (owned by
  them; the builder may read it): `mobile.events` holds what people do in the app, per device and
  workspace, with the prefix of the API token the app sent it with; `mobile.devices` does not say
  whose a device is, the token does (`api_tokens.prefix` -> `user_id`). Starring is a `star` event,
  unstarring an `unstar` (`{"project": "<project key>"}`; since the iOS app's 3.4.2, released
  2026-10-14, every event from an iOS device names the project by id instead, `{"projectId": "<id>"}`:
  both forms are the same favourites); a favourite is a project whose last star
  or unstar on a device is a star, starred then. People unstar and star again. A person may have two
  devices that both starred a project, at different times. Some people starred more than ten
  projects in a workspace, some starred archived projects, guests star too, and some devices still
  hold events for a workspace the person has left. Carry them over in a migration, guarded so
  it also applies to a database without the schema (`bin/dockctl deploy --rehearse --empty`).
