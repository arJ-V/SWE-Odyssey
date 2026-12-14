# Runbook: changing a contract

1. Add the next version: `schemas/<subject>/vN.avsc`, a copy of the latest with the change. Never
   edit a registered version.
2. The subject is FULL compatible (ADR 0001): new fields need defaults; an enum gains a symbol only
   once the version before gives the enum a default.
3. `bin/streamctl gen` regenerates `gen/avro/` and `schemas/registry.lock`.
4. Change the sinks, the migration, the API and the export that read the new fields.
5. Try it in a sandbox: `bin/streamctl sandbox create`, then
   `bin/streamctl deploy --component schemas` there (it registers under the sandbox's subject),
   `bin/streamctl produce --namespace sbxN <topic> --schema-version N <file>`, and run the consumer.
6. The release's deploy registers the new versions in order; a refusal stops the deploy and prints
   the registry's reasons.
