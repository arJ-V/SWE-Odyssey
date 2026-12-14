# Runbook: sandboxes

`bin/streamctl sandbox create` makes sandbox N (ADR 0006) and prints the line to use it:

```
export SY_NAMESPACE=sbx1 PGDATABASE=sy_sbx_1
```

In that shell every streamctl command, `bin/streamctl up` and the processes work on the sandbox's
copies: topics `sbx1.<topic>`, groups `sbx1.<group>`, subjects `sbx1.<subject>`, database
`sy_sbx_1`. The database is a copy of the production template (as restored, before anyone's
changes); the topics and groups are copied as they are at the moment of the copy. `up`, `down` and
`status` in that shell act on the sandbox's processes only (pid files and logs under
`var/run/sbx1/` and `var/log/sbx1/`); in a shell without `SY_NAMESPACE` they act on the deployed
environment's (`var/run/`, `var/log/`).

At most two sandboxes are live at a time. `bin/streamctl sandbox list`, `bin/streamctl sandbox
drop N`. `bin/streamctl dev seed` loads the development fixtures into a sandbox.
