# Writing and shipping a release step

1. `bin/mvctl ops list` shows the steps this environment has recorded. Take the next free
   number after the highest one listed (numbers are never reused, ADR 0011).
2. Add `deploy/releases/NNNN_<name>.py`:

   ```python
   """Move the widgets to the new store."""     # one line: it is recorded with the step

   from common import assets

   def run() -> dict:
       ...
       return {"moved": 12}
   ```

   The module runs inside `mv-release` (packaged with `common/` and `profiles/`); its role is
   `iam/mv-release-role.json`. Look at what is stored before deciding what to change: list the
   bucket, read a few records, count.
3. Make it safe to repeat: a second run after a partial one must finish the job, not do it twice.
4. Deploy (`python3 deploy/deploy.py --all`, or the components you changed and then `release`).
   The deploy prints each step it runs and what it returned; `mvctl ops list` shows it recorded.

A step that raises is not recorded: fix it and deploy again. Logs:
`aws logs tail /aws/lambda/mv-release --since 10m`.
