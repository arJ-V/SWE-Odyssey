# Runbook: deploying

Everything is deployed from the repository with `deploy/deploy.py` (or `bin/gridctl deploy`,
which calls it).

```sh
python3 deploy/deploy.py --list                  # components and their order
python3 deploy/deploy.py --all                   # everything, in order
python3 deploy/deploy.py --component enricher    # one component (repeat the flag for more)
```

- Components are idempotent. Deploying twice changes nothing the second time.
- A component deploys the functions listed for it in `README.md`. A function runs new code only
  after its component has been deployed, and code under a shared directory (`common/`, `model/`,
  `schemas/`, `projections/`, `config/`) is part of every function.
- New infrastructure goes into the component it belongs to, or into a new module in
  `deploy/components/` with a docstring, an `ORDER` and a `deploy()` function. Use the helpers in
  `deploy/support.py`; they create what is missing and bring what exists in line.
- Run `bin/gridctl verify` before deploying. It reads the repository only and takes a second.
- Function logs: `aws logs tail /aws/lambda/<function> --since 10m`.

The deploy identity builds and operates the system but does not write its data: the table, the
internal queues and the status topic are written by the functions' roles only. To exercise a
change, put scans on the stream (`tools/emit_scan.py`) and look at the result.
