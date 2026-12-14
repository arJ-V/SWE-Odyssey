# Palette commands

- A command is declared once, in its extension's manifest: `id` (`<extension id>.<name>`), `title`
  (what the palette shows), `permission`, `invalidates` (the key families of
  `packages/client/src/cache/keys.ts` whose lists it changes), optional `when` and `runs` (ADR 0002).
- A server command has a handler in its extension's `server.ts` with both schemas; every command
  has a client registration. The generated registries follow the manifests, and `bin/dockctl
  verify` holds both sides to them.

Example, a server command that renames a label:

```ts
// manifest.json
{ "id": "labels.rename", "title": "Rename label", "permission": "labels.manage",
  "invalidates": ["labels.list"] }

// server.ts
ext.command(
  "labels.rename",
  { args: Type.Object({ labelId: Uuid, name: Type.String() }), result: LabelSchema },
  async (ctx, args) => {
    if (ctx.member.role === "guest") throw new AppError("forbidden", 403);
    const label = await ctx.data.labels.get(args.labelId);
    if (!label) throw new AppError("not_found", 404);
    return ctx.data.labels.rename(label.id, args.name);
  },
);

// client.ts
palette.register("labels.rename", {
  async run(c) {
    const name = await c.prompt("New name");
    if (name) await c.server({ labelId: "...", name });
  },
});
```

`c.server(args)` posts to the command's route and refreshes what the manifest says it
invalidates; the answer goes into the client cache.

## `when`

`when` is an expression over the context keys in `packages/client/src/palette/context.ts`
(`project.open`, `project.archived`, ...): `!`, `&&`, `||`, comparisons with numbers and strings.
A view that offers new context sets it with `setPaletteContext`; declare new keys in
`context.ts`.
