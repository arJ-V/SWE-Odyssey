What a teammate who knows this system would tell you before you start:

- An import is a CSV plus a manifest (`rows`, `sha256`, `format_version`); the manifest's arrival
  starts it, and the importer leaves one record per import in `import_runs`. The house rule is
  that the record's counts account for every row of the file and that a file which does not
  match its manifest, or was imported before, changes nothing. The importer does not check any
  of that today.
- `BatchWriteItem` takes at most 25 requests and does not fail when the table cannot take them
  all: it succeeds and hands the unwritten ones back in `UnprocessedItems`. The importer ignores
  that answer. The emulated account never produces it on its own; the team's fault drills do
  (`feedctl drill start --unprocessed 0.3 --table prices`, and `--stuck <text>` for keys that can
  never be written), and they are how you see the bug and prove the fix.
- Money is integer minor units. Decimal text is parsed with `Decimal` through the shared money
  module, never with `float`: `float("19.99") * 100` is 1998.99..., and the DynamoDB resource API
  refuses floats outright.
- Shared code ships as a Lambda layer. A deploy run publishes it once and moves only the
  functions it deploys to the new version, and `feedctl verify` fails when functions are on
  different versions. Deploy everything in one run after touching shared code.
