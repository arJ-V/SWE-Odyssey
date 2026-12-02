# Contributing

- Run `bin/deskctl verify` before you ask for review. It reads the repository only (no AWS calls)
  and names the rule and the file for everything it finds. A change that does not pass is not merged.
- Ship through `deploy/deploy.py`. Reviewers compare what runs in the account with what the
  repository builds; code uploaded by hand is treated as an incident.
- One component per part of the system. New infrastructure goes into the component that owns it,
  or a new file in `deploy/components/` with a docstring, an `ORDER` and an idempotent `deploy()`.
- A new rule for `deskctl verify` is a new file in `gate/rules/` with `RULE` and `check(repo)`;
  the engine finds it by listing the directory.
- Decisions that outlive a ticket get a record in `docs/adr/`. Procedures that an on-call person
  will need go into `docs/runbooks/`.
- Python 3.11, standard library and boto3 only in `services/` and `common/`.
