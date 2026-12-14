# Release steps

One-off changes to what is stored in an environment (records, objects, settings) ship as release
steps, never as manual commands: `NNNN_<name>.py` here, with a one-line docstring and a function
`run() -> dict`. The deploy runs every step the environment has not recorded, in number order,
inside the function `mv-release` (`deploy/components/release.py`), and records it in
`ops_applied`. See docs/adr/0011-release-steps.md and docs/runbooks/release-steps.md.

Steps that every environment has run are removed from the repository. Their numbers stay taken:
`bin/mvctl ops list` shows what an environment has recorded.
