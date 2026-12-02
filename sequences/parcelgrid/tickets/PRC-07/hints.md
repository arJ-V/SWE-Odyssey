# What a teammate would tell you first

- **Key grammar.** State attributes are written by `ParcelState` in `model/entities.py` and
  documented in `docs/keys.md`; table writes outside `model/` fail `gridctl verify`.
- **Status graph.** `gridctl verify` checks every status against the tracking API's
  presentation map and the notifier's templates. The template key for a status is its `legacy`
  code while the graph declares one, and the status name once it does not, so the graph, the
  templates and the notifier's lookup have to change together.
- **Backfills.** A rewrite of stored items is an entry of `kind: backfill` in
  `projections/registry.yaml` with a `rebuild` function; it runs inside pg-rebuilder
  (`gridctl rebuild <name>`) and the `seed` component runs every backfill on each deploy.
- **Reads page.** A scan returns at most 1 MB per request; the states are spread over several
  pages, so a backfill has to follow the last evaluated key until there is none.
- **API releases.** Routes live in the tracking component's `ROUTES`; a fixed answer such as a
  410 is a `mock` route. Nothing changes on the `prod` stage until `API_RELEASE` gets a new value
  and the component is deployed.
- The status message's readers are pg-notifier and pg-billing; its writers are the projector's
  status feed and pg-escalator, both through `common/publisher.py`.
- `model/` and `common/` are packaged into every function: deploy every component.
