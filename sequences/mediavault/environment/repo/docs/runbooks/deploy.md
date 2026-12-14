# Deploying

Everything is deployed by `deploy/deploy.py`, from the repository as it is on disk.

```sh
python3 deploy/deploy.py --list
python3 deploy/deploy.py --component ingest      # one component; repeat --component for more
python3 deploy/deploy.py --all
bin/mvctl deploy --component ingest               # the same, through the tool
```

Components are idempotent and deploy in the order `--list` shows. Before deploying run
`bin/mvctl verify`; a change that fails it does not ship.

Things that catch people out:

- A function is packaged from its own `services/<name>/` directory plus `common/` and
  `profiles/`. After a change to shared code or to a profile, deploy every component whose
  function uses it.
- The state machine definition is deployed by `render`, role policies by the component that
  owns the role.
- Route changes need a new `REVISION` (docs/runbooks/api-changes.md).
- Changes to what is stored (records, objects, settings) are release steps in
  `deploy/releases/`, run by the `release` component (docs/runbooks/release-steps.md).
- Logs: `aws logs tail /aws/lambda/<function> --since 10m`.
