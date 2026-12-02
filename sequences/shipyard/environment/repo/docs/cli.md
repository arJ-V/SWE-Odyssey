# shipctl

| Command | What it does |
|---|---|
| `shipctl deploy <service>` | Release the service through the pipeline. Exit 0 when the release succeeded, 1 when it failed or could not start. |
| `shipctl push --force <service>` | Legacy. Overwrite the function in place. Only for services whose manifest says `release: legacy-push`. |
| `shipctl status [<service>]` | Alias, live version, last successful release and lock, per service. |
| `shipctl history <service> [--limit N]` | Release records, newest first. |
| `shipctl verify [--rule ID]` | Run the verify gate. Exit 1 when a rule is broken. |

Conventions:

- Every command that prints state takes `--json` and then prints one JSON document on stdout.
  Progress and errors go to stderr.
- Exit status 0 means the command did what was asked; 1 means it did not; 2 is a usage error.
- A subcommand is a module in `cli/` with `register(subparsers)`. `bin/shipctl` finds them by
  listing the directory and is not edited to add or remove a command.
