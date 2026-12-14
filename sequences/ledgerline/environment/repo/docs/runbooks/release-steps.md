# Release steps

A release that must change an environment's data ships a release step (ADR-0013). See
`deploy/ops/README.md` for the file format.

```sh
bin/ledgerctl ops list                        # what this environment has applied, and the next number
python3 deploy/deploy.py --component ops      # apply what is new (deploy --all does this last)
```

Writing one:

1. Take the next number after the highest in `ledgerctl ops list`.
2. Look at what the environment holds and act on that; do not hard-code what you saw in one
   environment unless it is the same everywhere.
3. Change ledger data only with maintenance postings (`common/maintenance.py`, ADR-0018), and
   console data only through the console.
4. Make it safe to run where there is nothing to do.
5. Deploy. A step that fails stops the deploy and is not recorded; fix it and deploy again.
